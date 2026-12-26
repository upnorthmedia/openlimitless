"""Public speech as the pendant would have recorded it, and what was said in it.

Each source here is fixed to one version and gives stretches of about 5 minutes, the length the worker
gives an engine at a time. docs/accuracy.md says what each set is for.
"""

import csv
import hashlib
import io
import json
import random
import re
import tarfile
import urllib.request
import wave
import zipfile
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from functools import cache
from pathlib import Path
from time import sleep
from typing import Any
from xml.etree import ElementTree

import av
import numpy as np
from huggingface_hub import HfFileSystem, hf_hub_download, snapshot_download
from huggingface_hub.utils import disable_progress_bars

from openlimitless.recordings.ogg import ogg_opus
from openlimitless.recordings.samples import RATE

# The averages are over these five. Settings may be chosen on the first group only: the second says
# whether they also help speech nobody looked at.
TUNING = ("worn", "table", "room", "accents", "terms")
HELD_BACK = tuple(f"held-{name}" for name in TUNING)
GROUPS = {"tuning": TUNING, "held-back": HELD_BACK}
SILENT = ("silence", "held-silence")
SETS = (*TUNING, "people", "silence", *HELD_BACK, "held-people", "held-silence")
# An engine hears these a second time with a word list.
LISTED = tuple(name for name in SETS if name not in SILENT)
# In these nobody says a name from the list, so each one written is a mistake.
NAMELESS = tuple(name for name in LISTED if name.rpartition("-")[2] not in ("terms", "people"))

_CHIME = ("chimechallenge/chime6", "efe5ac217c6d630ecd9cb94786baa8cd355cce4b")
_NOTSOFAR = ("microsoft/NOTSOFAR", "ba8fd0f034ce185fe4d24f47e53b4b8194795f07")
_EDACC = ("edinburghcstr/edacc", "d9ae7bd344f0562b766ec93ee5ce8f2f9568ce66")
_CONTEXTASR = ("MrSupW/ContextASR-Bench", "7906fd98d1d093bf244df80e726e07fc8afed6a6")
_HUSH = ("udgamlabs/hush-bench", "f8785d3ecf6171def7f113dba555b8a963f6226f")
_KOKORO = ("onnx-community/Kokoro-82M-v1.0-ONNX", "1939ad2a8e416c0acfeecc08a694d14ef25f2231")

_AMI = "https://groups.inf.ed.ac.uk/ami/"
_AMI_WORDS = "AMICorpusAnnotations/ami_public_manual_1.6.2.zip"
_AMI_SHA256 = {
    "EN2002a.Array1-01.wav": "6c0644431679e59adc70129f2ba6c2fb737fa731cf1ffe8a033cd7f0c441170e",
    "ES2004a.Array1-01.wav": "6936edac5d0904fc5c4ab175546c5cc5366601fdc1b1e5183a6ea2c10f05d150",
    "ES2011b.Array1-01.wav": "9b194efd606e44b14f74845a90d9aa9f592d084d30f9ae312faf857866040ec6",
    "IB4002.Array1-01.wav": "1557798b61a3673c636bd7018949daada1d4f3b53fcbc16cc804be1e40a7031d",
    "IS1008b.Array1-01.wav": "037e723a01725fe5119c006bd153c06c3025186710979180c068a81a484e3789",
    "IS1009b.Array1-01.wav": "d4f4556adb90eac335d3a50e5cfcd36b3186e8de0ba1b3f0b07a3d21088e7ba3",
    "TS3003c.Array1-01.wav": "b2957066c100051d7835ac50231ec55ad5f35fafb2e2a9340670a0acaefb4173",
    "TS3004b.Array1-01.wav": "c23493df44c3be46665d6e78484f695c95164e48561d96d00c6c3c1ff156825f",
    "ami_public_manual_1.6.2.zip": "b56e5babb2496b8795deeeda7e71178d7fbc9963f94276cf2a3f4b56ebbc9f9d",
}


@dataclass(frozen=True)
class Said:
    start: float
    """In seconds from the start of the stretch, as in words."""
    end: float
    text: str
    who: str = ""
    words: list[tuple[str, float, float]] = field(default_factory=list)
    """Only where a person or an aligner gave each word a time."""


@dataclass(frozen=True)
class Stretch:
    set: str
    name: str
    said: list[Said]
    seconds: float = 0
    names: list[str] = field(default_factory=list)
    """What has to come out spelled like this, once for each time it was said."""
    listed: list[str] = field(default_factory=list)
    """The word list an owner would have made for it."""


type Sound = np.ndarray
"""16 kHz mono, as floats on the scale of 16-bit samples."""
type Found = Iterator[tuple[Stretch, Sound]]


def prepare(folder: Path) -> None:
    """Makes the sets that are not in the folder yet. Downloads are deleted as soon as they are used."""
    folder.mkdir(parents=True, exist_ok=True)
    makers = [
        make
        for make, names in _MAKERS.items()
        if not all((folder / f"{name}.json").exists() for name in names)
    ]
    if not makers:
        return
    print("Preparing the public speech. This downloads about 15 GB once and keeps about 60 MB.", flush=True)
    disable_progress_bars()
    with ThreadPoolExecutor(len(makers)) as pool:
        for done in as_completed([pool.submit(_keep, make, folder) for make in makers]):
            done.result()


def _keep(make: Callable[[Path], Found], folder: Path) -> None:
    downloads = folder / "downloads" / make.__name__.strip("_")
    downloads.mkdir(parents=True, exist_ok=True)
    found: dict[str, list[dict[str, Any]]] = {name: [] for name in _MAKERS[make]}
    for number, (stretch, sound) in enumerate(make(downloads)):
        packets = pendant_packets(sound)
        (folder / f"{stretch.name}.opus").write_bytes(ogg_opus(packets, serial=number))
        found[stretch.set].append(asdict(stretch) | {"seconds": len(packets) / 50})
    for name, stretches in found.items():
        # Last, so a set that is there is whole.
        (folder / f"{name}.json").write_text(json.dumps(stretches, ensure_ascii=False))
        minutes = sum(stretch["seconds"] for stretch in stretches) / 60
        print(f"  {name}: {len(stretches)} stretches, {minutes:.0f} minutes", flush=True)
    for file in sorted(downloads.rglob("*"), reverse=True):
        file.rmdir() if file.is_dir() else file.unlink()


def fingerprint(stretches: list[dict[str, Any]]) -> str:
    """Changes with what was said, when, or what counts as a name."""
    return hashlib.sha256(json.dumps(stretches, sort_keys=True).encode()).hexdigest()[:16]


def pendant_packets(sound: Sound) -> list[bytes]:
    """Squeezes the sound as the pendant does: 20 ms at a time into 41 bytes, without the parts of Opus
    made for speech. A captured page holds the same kind of packets."""
    encoder = av.CodecContext.create("libopus", "w")
    encoder.sample_rate, encoder.layout, encoder.format = RATE, "mono", "s16"
    encoder.bit_rate = 16_400
    encoder.options = {"application": "lowdelay", "vbr": "off", "frame_duration": "20"}
    size = RATE // 50
    if not np.isfinite(sound).all():
        raise ValueError("There is something in the sound that is not a number")
    samples = np.clip(np.round(sound), -32768, 32767).astype(np.int16)
    samples = np.pad(samples, (0, -len(samples) % size))
    packets: list[bytes] = []
    for at in range(0, len(samples), size):
        frame = av.AudioFrame.from_ndarray(samples[None, at : at + size], "s16", "mono")
        frame.sample_rate, frame.pts = RATE, at
        packets += map(bytes, encoder.encode(frame))
    # What comes out at the end is the encoder's own delay, not sound.
    return packets


def word_list(stretch: dict[str, Any]) -> list[str]:
    """What the owner would have listed for it. A conversation gets the names of 40 people not in it."""
    group = "held-people" if stretch["set"].startswith("held-") else "people"
    return stretch["listed"] or sorted({row["name"] for row in _names() if row["set"] == group})


@cache
def _names() -> list[dict[str, str]]:
    lines = Path(__file__).with_name("names.tsv").read_text().splitlines()
    return list(csv.DictReader(lines, delimiter="\t", quoting=csv.QUOTE_NONE))


def _chime(downloads: Path) -> Found:
    """Two dinner parties, through the microphones their guests wore."""
    sessions = ("S02", "S09")
    with _member_stream("data/CHiME6_transcriptions.tar.gz") as archive:
        spoken = {
            Path(member.name).stem: json.load(archive.extractfile(member))
            for member in archive
            if Path(member.name).parent.name == "dev" and Path(member.name).stem in sessions
        }
    files: dict[str, Path] = {}
    with _member_stream("data/CHiME6_dev.tar.gz") as archive:
        # 11 GB in no useful order, of which 4 GB are these eight files.
        for member in archive:
            name = Path(member.name).name
            if re.fullmatch(r"S\d\d_P\d\d\.wav", name):
                archive.extract(member, downloads, filter="data")
                files[Path(name).stem] = downloads / member.name
                if len(files) == 8:
                    break
    for session in sessions:
        said = [
            Said(
                _seconds(turn["start_time"]), _seconds(turn["end_time"]),
                re.sub(r"\[[^]]*\]", "", turn["words"]), turn["speaker"],
            )
            for turn in spoken[session]
        ]  # fmt: skip
        end = max(turn.end for turn in said)
        for index, name in enumerate(sorted(name for name in files if name.startswith(session))):
            for half in range(2):
                start = end * (0.06 + 0.11 * (index + 4 * half))
                yield _cut("worn", name, files[name], said, start, start + 270)
            # Between two of the others, each at another point of the dinner.
            start = end * (0.06 + 0.11 * (index + 4 * (index % 2) + 0.5))
            yield _cut("held-worn", name, files[name], said, start, start + 240)


def _member_stream(file: str) -> tarfile.TarFile:
    repository, revision = _CHIME
    remote = HfFileSystem().open(f"datasets/{repository}@{revision}/{file}", block_size=2**26)
    return tarfile.open(fileobj=remote, mode="r|gz")


def _seconds(clock: str) -> float:
    hours, minutes, seconds = clock.split(":")
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def _ami(downloads: Path) -> Found:
    """Meetings through one microphone in the middle of the table."""
    with zipfile.ZipFile(_ami_file(_AMI_WORDS, downloads)) as words:
        for name, meetings in {
            "table": ("ES2004a", "IS1009b", "TS3003c", "EN2002a"),
            "held-table": ("ES2011b", "IS1008b", "TS3004b", "IB4002"),
        }.items():
            for meeting in meetings:
                said = [
                    turn
                    for file in sorted(words.namelist())
                    if re.fullmatch(rf"words/{meeting}\.\w\.words\.xml", file)
                    for turn in _ami_turns(words.read(file), file.split(".")[1])
                ]
                end = max(turn.end for turn in said)
                places = (0.4,) if name == "held-table" else (0.12, 0.55) if end > 1200 else (0.05, 0.5)
                recorded = _ami_file(
                    f"AMICorpusMirror/amicorpus/{meeting}/audio/{meeting}.Array1-01.wav", downloads
                )
                for place in places:
                    yield _cut(name, meeting, recorded, said, end * place, end * place + 300)


def _ami_file(path: str, downloads: Path) -> Path:
    name = path.rpartition("/")[2]
    file = downloads / name
    # The server refuses now and then, for a minute or two at a time.
    for wait in (5, 10, 20, 30, 60, 60, 60, None):
        if file.exists() and hashlib.sha256(file.read_bytes()).hexdigest() == _AMI_SHA256[name]:
            return file
        try:
            with urllib.request.urlopen(_AMI + path, timeout=60) as answer:
                file.write_bytes(answer.read())
        except OSError:
            if wait is None:
                raise
            sleep(wait)
    raise RuntimeError(f"{name} is not the version these sets were made from")


def _ami_turns(xml: bytes, who: str) -> Iterator[Said]:
    """One person's words, in turns that end where they pause."""
    turn: list[tuple[str, float, float]] = []
    text = ""
    for item in ElementTree.fromstring(xml):
        if item.tag != "w" or not item.get("starttime") or not item.get("endtime") or not item.text:
            continue
        start, end = float(item.attrib["starttime"]), float(item.attrib["endtime"])
        if item.get("punc"):
            text += item.text if turn else ""
            continue
        if turn and start - turn[-1][2] > 0.5:
            yield Said(turn[0][1], turn[-1][2], text, who, turn)
            turn, text = [], ""
        turn.append((item.text, start, end))
        text += f" {item.text}"
    if turn:
        yield Said(turn[0][1], turn[-1][2], text, who, turn)


def _notsofar(downloads: Path) -> Found:
    """Meetings heard by one device across the room."""
    evaluation = "benchmark-datasets/eval_set/240825.1_eval_full_with_GT/MTG/"
    development = "benchmark-datasets/dev_set/240825.1_dev1/MTG/"
    wanted = [
        ("room", evaluation, meeting)
        for meeting in ("32000", "32029", "32060", "32080", "32101", "32183", "32261", "32322")
    ] + [("held-room", development, meeting) for meeting in ("30860", "30870", "30880", "30900", "30918")]
    for name, folder, number in wanted:
        meeting = f"MTG_{number}"
        turns = json.loads(
            _file(_NOTSOFAR, f"{folder}{meeting}/gt_transcription.json", downloads).read_text()
        )
        said = [
            Said(
                turn["start_time"], turn["end_time"], re.sub(r"<[^>]*>", "", turn["text"]),
                turn["speaker_id"],
                [(word, start, end) for word, start, end in turn["word_timing"] if not word.startswith("<")],
            )
            for turn in turns
        ]  # fmt: skip
        recorded = _file(_NOTSOFAR, f"{folder}{meeting}/sc_meetup_0/ch0.wav", downloads)
        yield _cut(name, meeting, recorded, said, 10, 320)


def _edacc(downloads: Path) -> Found:
    """Conversations over the internet in many accents, up to 4 minutes of each."""
    import pyarrow.parquet

    tuned: set[str] = set()
    for name, files in {
        "accents": ("00002-of-00010-2b021baedb4deb8a", "00004-of-00010-806407c9bc68112a",
                    "00007-of-00010-ea5ed4464ecff3c9"),
        "held-accents": ("00005-of-00010-9c97c4c4c8d01f82", "00009-of-00010-648ce5002d124496"),
    }.items():  # fmt: skip
        clips: dict[str, list[tuple[Sound, str, str]]] = {}
        for file in files:
            table = pyarrow.parquet.ParquetFile(_file(_EDACC, f"data/test-{file}.parquet", downloads))
            for batch in table.iter_batches(64, columns=["speaker", "text", "accent", "audio"]):
                for row in batch.to_pylist():
                    kept = clips.setdefault(row["accent"], [])
                    if (
                        "IGNORE_TIME_SEGMENT" in row["text"]
                        or row["accent"] in tuned
                        or sum(len(sound) for sound, *_ in kept) >= 240 * RATE
                    ):
                        continue
                    sound = _sound(io.BytesIO(row["audio"]["bytes"]))
                    if len(sound) >= RATE:
                        kept.append((sound, re.sub(r"<[^>]*>", " ", row["text"]), row["speaker"]))
        for accent, kept in sorted(clips.items()):
            # Too few clips of an accent say little about it.
            if sum(len(sound) for sound, *_ in kept) >= 200 * RATE:
                yield _joined(name, re.sub(r"\W+", "_", accent), kept)
        tuned |= clips.keys()


def _contextasr(downloads: Path) -> Found:
    """Computer voices talking about companies, people and products with rare names."""
    texts = _file(_CONTEXTASR, "ContextASR-Speech_English.jsonl", downloads).read_text().splitlines()
    known = {row["uniq_id"]: row for row in map(json.loads, texts)}
    repository, revision = _CONTEXTASR
    archive = "audio/ContextASR-Speech/English/ContextASR-Speech_English_1.tar"
    remote = HfFileSystem().open(f"datasets/{repository}@{revision}/{archive}", block_size=2**24)
    with tarfile.open(fileobj=remote, mode="r|") as clips:
        for number, member in enumerate(clip for clip in clips if clip.isfile()):
            if number == 100:
                break
            clip = Path(member.name).stem
            row = known[clip]
            names = row["entity_list"]
            stretch, sound = _joined(
                "terms" if number < 70 else "held-terms", clip,
                [(_sound(io.BytesIO(clips.extractfile(member).read())), row["text"], "")],
            )  # fmt: skip
            yield Stretch(stretch.set, stretch.name, stretch.said, names=names, listed=names), sound


def _hush(downloads: Path) -> Found:
    """Quiet rooms, noise and music in which nobody speaks."""
    rows = list(csv.DictReader(_file(_HUSH, "clips.csv", downloads).open()))
    # Its makers ask not to tune on these.
    kept_out = {row["id"] for row in csv.DictReader(_file(_HUSH, "holdout.csv", downloads).open())}
    order = random.Random(1)
    chosen: list[tuple[str, str, list[str]]] = []
    for kind in ("silence", "noise", "music"):
        clips = [row for row in rows if row["category"] == kind and row["id"] not in kept_out]
        order.shuffle(clips)
        for number in range(5):
            files, seconds = [], 0.0
            while clips and seconds < 300:
                clip = clips.pop()
                files.append(clip["file"])
                seconds += float(clip["dur_s"])
            chosen.append(("silence" if number < 4 else "held-silence", f"{kind}-{number}", files))
    repository, revision = _HUSH
    snapshot_download(
        repository, repo_type="dataset", revision=revision, local_dir=downloads,
        allow_patterns=[file for *_, files in chosen for file in files],
    )  # fmt: skip
    for name, stretch, files in chosen:
        yield _joined(name, stretch, [(_sound(downloads / file), "", "") for file in files])


def _kokoro(downloads: Path) -> Found:
    """Personal names in everyday sentences, by computer voices in a room with echo and noise.

    names.tsv has the sound of every sentence written out, so no pronunciation dictionary is needed.
    """
    import onnxruntime

    rows = _names()
    symbols = json.loads(_file(_KOKORO, "tokenizer.json", downloads, "model").read_text())["model"]["vocab"]
    options = onnxruntime.SessionOptions()
    # Several threads add numbers up in another order each time, and the sound changes a little.
    options.intra_op_num_threads = options.inter_op_num_threads = 1
    voice = onnxruntime.InferenceSession(
        _file(_KOKORO, "onnx/model.onnx", downloads, "model"), options, ["CPUExecutionProvider"]
    )

    styles = {
        name: np.fromfile(_file(_KOKORO, f"voices/{name}.bin", downloads, "model"), np.float32)
        for name in {row["voice"] for row in rows}
    }

    def speak(row: dict[str, str]) -> Sound:
        ids = [symbols[symbol] for symbol in row["sounds"]]
        # A voice has a style for each length of text.
        style = styles[row["voice"]].reshape(-1, 1, 256)[len(ids)]
        [[sound]] = voice.run(
            None, {"input_ids": [[0, *ids, 0]], "style": style, "speed": np.ones(1, np.float32)}
        )
        sound = _resampled([_frame(sound, 24_000)])
        return sound / np.sqrt(np.square(sound).mean()) * 0.05 * 32768

    with ThreadPoolExecutor(4) as pool:
        spoken = list(pool.map(speak, rows))
    chance = np.random.default_rng(7)
    seconds = np.arange(RATE // 2) / RATE
    echo = chance.standard_normal(len(seconds)) * 10 ** (-3 * seconds / 0.45)
    echo[:32] = 0
    echo *= 0.55 / np.sqrt(np.square(echo).sum())
    echo[0] = 0.8
    for name in ("people", "held-people"):
        mine = [(sound, row) for sound, row in zip(spoken, rows, strict=True) if row["set"] == name]
        listed = sorted({row["name"] for _, row in mine})
        for first in range(0, len(mine), 10):
            part = mine[first : first + 10]
            stretch, dry = _joined(name, str(first // 10), [(sound, row["text"], "") for sound, row in part])
            size = 2 ** int(np.ceil(np.log2(len(dry) + len(echo))))
            wet = np.fft.irfft(np.fft.rfft(dry, size) * np.fft.rfft(echo, size), size)[: len(dry)]
            hiss = chance.standard_normal(len(wet))
            rumble = np.cumsum(chance.standard_normal(len(wet)))
            rumble -= np.convolve(rumble, np.ones(400) / 400, "same")
            noise = rumble + hiss * rumble.std() * 0.5
            noise *= np.sqrt(np.square(wet).mean()) * 10 ** (-12 / 20) / noise.std()
            names = [row["name"] for _, row in part]
            yield Stretch(name, stretch.name, stretch.said, names=names, listed=listed), wet + noise


_MAKERS: dict[Callable[[Path], Found], tuple[str, ...]] = {
    _chime: ("worn", "held-worn"),
    _ami: ("table", "held-table"),
    _notsofar: ("room", "held-room"),
    _edacc: ("accents", "held-accents"),
    _contextasr: ("terms", "held-terms"),
    _hush: ("silence", "held-silence"),
    _kokoro: ("people", "held-people"),
}


def _file(source: tuple[str, str], path: str, downloads: Path, kind: str = "dataset") -> Path:
    repository, revision = source
    return Path(hf_hub_download(repository, path, repo_type=kind, revision=revision, local_dir=downloads))


def _cut(
    name: str, of: str, recorded: Path, said: list[Said], start: float, end: float
) -> tuple[Stretch, Sound]:
    """The part from about start to end, cut where nobody speaks so that no word is heard in half."""
    start, end = _pause(said, start), _pause(said, end)
    with wave.open(str(recorded)) as file:
        assert (file.getframerate(), file.getsampwidth()) == (RATE, 2)
        file.setpos(int(start * RATE))
        samples = np.frombuffer(file.readframes(int((end - start) * RATE)), "<i2")
        sound = samples.reshape(-1, file.getnchannels()).mean(axis=1)
    inside = [
        Said(
            turn.start - start, turn.end - start, turn.text, turn.who,
            [(word, begins - start, ends - start) for word, begins, ends in turn.words],
        )
        for turn in sorted(said, key=lambda turn: turn.start)
        if start <= (turn.start + turn.end) / 2 < end
    ]  # fmt: skip
    return Stretch(name, f"{name}-{of}-{int(start)}", inside), sound


def _pause(said: list[Said], near: float) -> float:
    for tenths in range(600):
        for moment in (near + tenths / 10, near - tenths / 10):
            if moment >= 0 and not any(turn.start < moment < turn.end for turn in said):
                return moment
    return near


def _joined(name: str, of: str, clips: Iterable[tuple[Sound, str, str]]) -> tuple[Stretch, Sound]:
    """Clips one after another, with half a second between them."""
    said: list[Said] = []
    sounds: list[Sound] = []
    at = 0
    for sound, text, who in clips:
        if text.strip():
            said.append(Said(at / RATE, (at + len(sound)) / RATE, text, who))
        sounds += [sound, np.zeros(RATE // 2)]
        at += len(sound) + RATE // 2
    return Stretch(name, f"{name}-{of}", said), np.concatenate(sounds)


def _sound(file: Path | io.BytesIO) -> Sound:
    with av.open(file) as container:
        return _resampled(container.decode(audio=0)) * 32768


def _frame(sound: np.ndarray, rate: int) -> av.AudioFrame:
    frame = av.AudioFrame.from_ndarray(sound.astype(np.float32).reshape(1, -1), "flt", "mono")
    frame.sample_rate = rate
    return frame


def _resampled(frames: Iterable[av.AudioFrame]) -> np.ndarray:
    resampler = av.AudioResampler("flt", "mono", RATE)
    return np.concatenate([part.to_ndarray()[0] for f in [*frames, None] for part in resampler.resample(f)])
