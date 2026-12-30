"""The accuracy check hears what the pendant would send, counts right, and stops what makes it worse.

docs/accuracy.md: the bars. The check itself takes too long to run here. These tests
read the baselines it saved, which are counts from real runs of the engines.
"""

import copy
import json
import os
import sys
from pathlib import Path
from typing import Any
from unittest import mock

import numpy as np
import pytest
from pendant import captured_page, invoice

from accuracy.__main__ import BASELINES, main
from accuracy.score import (
    align,
    compare,
    count_names,
    count_words,
    count_wrong_names,
    word_starts,
    wrong,
    wrong_names,
)
from accuracy.sets import GROUPS, pendant_packets
from wordfob.recordings.flash_page import read_page
from wordfob.recordings.samples import stretch

type Scores = dict[str, Any]


@pytest.fixture
def whisper() -> Scores:
    return json.loads((BASELINES / "faster-whisper-small.json").read_text())


@pytest.fixture
def parakeet() -> Scores:
    return json.loads((BASELINES / "parakeet-parakeet-tdt-0-6b-v3.json").read_text())


def lose_words(scores: Scores, names: tuple[str, ...], points: float) -> None:
    """That many more of every 100 words are missing in each of these sets."""
    for name in names:
        words = scores["sets"][name]["words"]
        first = next(iter(words.values()))
        first[2] += round(sum(said for said, *_ in words.values()) * points / 100)


def test_sound_is_squeezed_into_the_pendants_own_kind_of_packets() -> None:
    real = read_page(captured_page("3937")).packets
    spoken = stretch(invoice(), 0)
    packets = pendant_packets(spoken * 32768)
    assert len(packets) == len(invoice())
    # Their length, and the first byte, which says what kind of Opus they are.
    assert {(len(packet), packet[0]) for packet in packets} == {(len(packet), packet[0]) for packet in real}
    # The same sound comes out, at the same time to within the encoder's delay.
    out = stretch(packets, 0)
    shifted = [np.corrcoef(spoken[: len(spoken) - by], out[by:])[0, 1] for by in range(80)]
    assert max(shifted) > 0.9


class Prepared(Exception):
    """Ends the check once it knows its folder and its engine, before it downloads anything."""


@mock.patch.dict(os.environ)
def test_the_check_reads_settings_from_before_the_name_wordfob(monkeypatch: pytest.MonkeyPatch) -> None:
    """The rename's brief: "read an old setting when the new one is absent"."""

    def prepare(folder: Path) -> None:
        raise Prepared(folder, os.environ.get("WORDFOB_TRANSCRIBE_ENGINE"))

    monkeypatch.setattr("accuracy.__main__.prepare", prepare)
    monkeypatch.setattr(sys, "argv", ["accuracy"])
    for name in ("WORDFOB_ACCURACY_DIR", "WORDFOB_TRANSCRIBE_ENGINE"):
        os.environ.pop(name, None)
    os.environ["OPENLIMITLESS_ACCURACY_DIR"] = "/Volumes/Speech"
    os.environ["OPENLIMITLESS_TRANSCRIBE_ENGINE"] = "parakeet"
    with pytest.raises(Prepared) as ready:
        main()
    assert ready.value.args == (Path("/Volumes/Speech"), "parakeet")


def test_words_names_and_times_are_counted_as_a_person_would() -> None:
    said = {
        "said": [
            {
                "text": "Um, I told Kirsten twenty people came.",
                "words": [["told", 1.0, 1.2], ["came", 3.0, 3.3]],
            },
            {"text": "Kirsten's color was gray, okay?", "words": [["gray", 5.0, 5.4]]},
        ],
        "names": ["Kirsten", "Kirsten"],
    }
    # A filler left out, a number in figures and British spelling are no mistakes.
    fine = "I told Kirsten 20 people came. Kirsten's colour was grey, okay?"
    assert count_words(said, fine)[1:] == [0, 0, 0]
    # "Kristen" is changed, "color" is missing and "then" is added.
    heard = "I told Kristen 20 people came. Kirsten's was gray, okay then?"
    assert count_words(said, heard)[1:] == [1, 1, 1]
    assert count_names(said, heard) == [1, 2]
    # Kirsten was said twice, and Soren never.
    listed = ["Kirsten", "Soren", "Deepak"]
    assert count_wrong_names(said, listed, fine) == 0
    assert count_wrong_names(said, listed, f"{fine} Soren's here, Kirsten.") == 2
    timed = [["told", 1.5, 1.6], ["Came.", 2.9, 3.1], ["great", 9.0, 9.1]]
    assert word_starts(said, timed) == pytest.approx([0.5, 0.1])


def test_a_word_said_once_is_not_matched_with_a_repeat_far_away() -> None:
    assert align(["a", "b", "c"], ["b", "c", "b"]) == [(0, None), (1, 0), (2, 1), (None, 2)]


def test_a_run_like_the_baseline_passes(whisper: Scores, parakeet: Scores) -> None:
    for scores in (whisper, parakeet):
        assert compare(copy.deepcopy(scores), scores)[1] == []


@pytest.mark.parametrize("group", GROUPS)
def test_an_average_half_a_point_worse_stops_the_change(whisper: Scores, group: str) -> None:
    """Each of its sets alone stays well inside its own bar."""
    worse = copy.deepcopy(whisper)
    lose_words(worse, GROUPS[group], 0.4)
    assert compare(worse, whisper)[1] == []
    lose_words(worse, GROUPS[group], 0.2)
    [reason] = compare(worse, whisper)[1]
    assert reason.startswith(f"The {group} average is 0.6 points worse")


def test_one_set_two_points_worse_stops_the_change(whisper: Scores) -> None:
    worse = copy.deepcopy(whisper)
    lose_words(worse, ("table",), 1.9)
    assert compare(worse, whisper)[1] == []
    lose_words(worse, ("table",), 0.3)
    # A fifth of it is in the average, which is still inside its bar.
    assert compare(worse, whisper)[1] == ["table is 2.2 points worse, and 2 are allowed"]


@pytest.mark.parametrize("name", ["people", "people+list"])
def test_names_three_points_worse_stop_the_change(whisper: Scores, name: str) -> None:
    worse = copy.deepcopy(whisper)
    # Of 80 names, 2 are 2.5 points and 3 are 3.75.
    worse["sets"][name]["names"][0] -= 2
    assert compare(worse, whisper)[1] == []
    worse["sets"][name]["names"][0] -= 1
    assert compare(worse, whisper)[1] == [f"{name} has 3.8 points fewer names right, and 3 are allowed"]


@pytest.mark.parametrize("group", GROUPS)
def test_one_more_name_an_hour_that_nobody_said_stops_the_change(whisper: Scores, group: str) -> None:
    """The plan the owner approved: at most 2 an hour, which the count has to be able to tell."""
    worse = copy.deepcopy(whisper)
    listening = [name for name in GROUPS[group] if not name.endswith("terms")]
    hours = sum(whisper["sets"][name]["minutes"] for name in listening) / 60
    heard = worse["sets"][f"{listening[0]}+list"]
    heard["wrong_names"] += int(hours)
    assert compare(worse, whisper)[1] == []
    heard["wrong_names"] += 1
    [reason] = compare(worse, whisper)[1]
    assert f"more names an hour that nobody said in {group}, and 1 is allowed" in reason


@pytest.mark.parametrize(
    ("group", "people", "before"), [("tuning", "people", 66), ("held-back", "held-people", 67)]
)
def test_parakeet_spells_as_many_names_without_inventing_them(
    parakeet: Scores, group: str, people: str, before: int
) -> None:
    """With 40 names: at most two unspoken names an hour, without losing ground to beam search."""
    extra, hours = wrong_names(parakeet, group)
    assert extra <= 2 * hours
    right, said = parakeet["sets"][f"{people}+list"]["names"]
    assert right >= before and said == 80


def test_one_more_word_where_nobody_spoke_stops_the_change(whisper: Scores) -> None:
    worse = copy.deepcopy(whisper)
    next(iter(worse["sets"]["silence"]["words"].values()))[3] += 1
    [reason] = compare(worse, whisper)[1]
    assert "in silence, up from" in reason


def test_the_two_real_runs_are_told_apart_by_what_each_does_worse(whisper: Scores, parakeet: Scores) -> None:
    """docs/accuracy.md has their scores."""
    reasons = "\n".join(compare(whisper, parakeet)[1])
    assert "The tuning average is 5.9 points worse" in reasons
    assert "The held-back average is 3.6 points worse" in reasons
    # Parakeet hears more words, which must not hide that it gets fewer names from the word list:
    # 76 of 80, where Whisper gets all of them.
    reasons = "\n".join(compare(parakeet, whisper)[1])
    assert "average" not in reasons
    assert "people+list has 5.0 points fewer names right" in reasons


def test_other_speech_than_the_baseline_heard_is_not_compared(whisper: Scores) -> None:
    other = copy.deepcopy(whisper)
    other["sets"]["room"]["fingerprint"] = "another"
    with pytest.raises(ValueError, match="The room set is not the one the baseline heard"):
        compare(other, whisper)


def test_a_baseline_keeps_no_words_anyone_said(whisper: Scores, parakeet: Scores) -> None:
    for scores in (whisper, parakeet):
        for counts in scores["sets"].values():
            assert all(isinstance(count, int) for row in counts["words"].values() for count in row)
            assert "heard" not in counts
        assert wrong(scores["sets"]["room"]["words"].values()) > 0
