"""Decodes Opus packets into the samples a transcription engine takes."""

from collections.abc import Iterator
from itertools import batched

import av
import numpy as np

RATE = 16_000
_SAMPLES_PER_PACKET = RATE // 50
_BLOCK = 50 * 60
# The first byte of the pendant's packets, for 20 ms of mono, with no sound after it.
_SILENT_PACKET = b"\xb8"
_LONGEST_WINDOW = 30 * 60 * RATE
# The decoder and the resampler need the sound before a place to be right at it. This many packets
# are a second.
WARM_UP = 50


def windows(packets: list[bytes]) -> Iterator[tuple[int, np.ndarray]]:
    """The audio as 16 kHz mono float samples, in stretches of about half an hour at most.

    Each comes with its start in milliseconds. A recording can last a whole day, which would not
    fit in memory at once. The cuts fall where it is quietest, so they do not split words.
    """
    start = 0
    held: list[np.ndarray] = []
    for block in _blocks(packets):
        held.append(block)
        if sum(map(len, held)) >= _LONGEST_WINDOW:
            window = np.concatenate(held)
            cut = quietest(window)
            yield start * 1000 // RATE, window[:cut]
            start += cut
            held = [window[cut:].copy()]
    if any(map(len, held)):
        yield start * 1000 // RATE, np.concatenate(held)


def stretch(packets: list[bytes], before: int) -> np.ndarray:
    """The sound of a few minutes from anywhere in a recording.

    That of the first packets, as many as before says, is left out. They are the WARM_UP packets
    ahead of the place, or fewer at the start of a recording.
    """
    return np.concatenate(list(_blocks(packets)))[before * _SAMPLES_PER_PACKET :]


def _blocks(packets: list[bytes]) -> Iterator[np.ndarray]:
    decoder = av.CodecContext.create("opus", "r")
    resampler = av.AudioResampler("flt", "mono", RATE)
    for batch in batched(packets, _BLOCK, strict=False):
        samples = []
        for packet in batch:
            try:
                frames = decoder.decode(av.Packet(packet))
            except av.InvalidDataError:
                # A silent packet in its place keeps every later word at its right time.
                frames = decoder.decode(av.Packet(_SILENT_PACKET))
            samples += [out.to_ndarray()[0] for frame in frames for out in resampler.resample(frame)]
        yield np.concatenate(samples)
    yield np.concatenate(
        [np.empty(0, np.float32), *(out.to_ndarray()[0] for out in resampler.resample(None))]
    )


def quietest(samples: np.ndarray) -> int:
    """Where to cut: the middle of the quietest half second in the last minute, between two packets."""
    end = len(samples) // _SAMPLES_PER_PACKET * _SAMPLES_PER_PACKET
    begin = max(end - 60 * RATE, 0)
    loudness = np.square(samples[begin:end].reshape(-1, _SAMPLES_PER_PACKET)).sum(axis=1)
    quiet = np.convolve(loudness, np.ones(25), "valid").argmin() + 12
    return begin + int(quiet) * _SAMPLES_PER_PACKET


def quietest_middle(samples: np.ndarray) -> int:
    """The quietest tenth of a second in the middle half."""
    quarter, tenth = len(samples) // 4, RATE // 10
    loudness = np.convolve(np.square(samples[quarter : 3 * quarter]), np.ones(tenth), "valid")
    return quarter + int(loudness.argmin()) + tenth // 2
