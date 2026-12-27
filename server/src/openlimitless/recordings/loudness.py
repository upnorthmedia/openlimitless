"""Evens out how loud speech is, so that someone across the table is heard like the wearer.

Only what an engine hears passes through here. The saved audio and the speaker labels do not.
"""

from collections.abc import Sequence

import av
import numpy as np
from av.filter import Graph

from openlimitless.recordings.engine import Engine, Transcription
from openlimitless.recordings.samples import RATE

# Frames of 250 ms, smoothed over 15 of them, made up to 20 times louder and to at most 0.8 of full
# scale. docs/accuracy.md has what every engine scores with these numbers.
_STEP = "framelen=250:gausssize=15:maxgain=20:peak=0.8"


class Evened:
    """An engine that hears the sound evened out, with its silence filter and its second listen."""

    reads_vocabulary = True

    def __init__(self, engine: Engine) -> None:
        self.name = engine.name
        self.model = engine.model
        self.engine = engine

    def transcribe(self, samples: np.ndarray, vocabulary: Sequence[str] = ()) -> Transcription:
        return self.engine.transcribe(even(samples), vocabulary)


def even(samples: np.ndarray) -> np.ndarray:
    """As many samples as it gets, each at its old place, so that a word's time stays right."""
    if not len(samples):
        return samples
    graph = Graph()
    graph.link_nodes(
        graph.add_abuffer(sample_rate=RATE, format="flt", layout="mono"),
        graph.add("dynaudnorm", _STEP),
        graph.add("aformat", "sample_fmts=flt"),
        graph.add("abuffersink"),
    ).configure()
    sound = av.AudioFrame.from_ndarray(samples[np.newaxis].astype(np.float32), "flt", "mono")
    sound.sample_rate = RATE
    graph.push(sound)
    graph.push(None)
    evened = []
    while True:
        try:
            evened.append(graph.pull().to_ndarray()[0])
        except (av.BlockingIOError, av.EOFError):
            return np.concatenate(evened)
