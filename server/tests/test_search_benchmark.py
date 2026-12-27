"""The search comparison must catch a spelling miss, an extra word and a jump hours too early separately."""

import json
from collections.abc import Callable
from dataclasses import astuple
from hashlib import sha256

from fastapi.testclient import TestClient
from search_benchmark.corpus import library
from search_benchmark.labels import Case, cases
from search_benchmark.load import add
from search_benchmark.score import changes, judge, listed

from openlimitless.db import Connection
from openlimitless.jobs import embed_segments


def test_comparison_topics_and_playback_labels_are_held_out() -> None:
    dev, held = cases("development"), cases("comparison")
    assert {case.topic for case in dev}.isdisjoint(case.topic for case in held)
    assert {slot for case in dev for slot, _ in case.targets}.isdisjoint(
        slot for case in held for slot, _ in case.targets
    )
    # The public comparison depends on these exact judgments, including which side each variant belongs to.
    for group, frozen in [
        (dev, "a8da11e3313ec537ce09599b9e3577379485d460f1b228d8c07c7b6f96a2faa1"),
        (held, "b92e12e5b57d5598dcdbb377abe45a818ca48e40daf379fd248f84a5c0f28a4f"),
    ]:
        assert sha256(json.dumps(list(map(astuple, group))).encode()).hexdigest() == frozen
    assert len({case.query for case in dev + held}) == len(dev) + len(held)


def example(query: str) -> Case:
    return next(case for case in cases("development") if case.query == query)


def seed(conn: Connection, owner: str, *numbers: int) -> None:
    for number, lines in library():
        if number in numbers:
            add(conn, owner, number, lines)
        if number == max(numbers):
            break


def hits(api: TestClient, q: str, mode: str = "words") -> list[tuple[int, int]]:
    response = api.get("/v1/search", params={"q": q, "mode": mode})
    response.raise_for_status()
    return listed(response.json())


def test_literal_name_needs_the_spoken_spelling(api: TestClient, conn: Connection, owner: str) -> None:
    seed(conn, owner, 206)
    case = example("Velquay")
    exact = judge(case, hits(api, "Vellquay"), {})
    matches = hits(api, case.query)
    assert not matches
    alternate = judge(case, matches, {})
    assert exact["recording@1"] and exact["moment@1"]
    assert not alternate["recording@5"] and not alternate["moment@5"]


def test_one_absent_word_blocks_a_literal_hit(api: TestClient, conn: Connection, owner: str) -> None:
    seed(conn, owner, 37)
    case = example("steamed stencils workshop")
    exact = judge(case, hits(api, "steamed stencils"), {})
    matches = hits(api, case.query)
    assert not matches
    extra = judge(case, matches, {})
    assert exact["recording@1"] and exact["moment@1"]
    assert not extra["recording@5"] and not extra["moment@5"]
    # The apps list the partial match that combined gives for it, so it counts as a hit.
    partial = judge(case, hits(api, case.query, "combined"), {})
    assert partial["recording@1"] and partial["moment@1"]


def test_combined_opens_the_phrase_over_three_hours_after_its_first_word(
    api: TestClient, conn: Connection, owner: str, work: Callable[..., None]
) -> None:
    seed(conn, owner, 0)
    embed_segments.queue_embedding(conn, owner)
    work("embed_segments")
    case = example("the amber compass")
    early = hits(api, "the")
    phrase = hits(api, case.query, "combined")
    assert phrase[0][1] - early[0][1] > 3 * 3600 * 1000
    correct = judge(case, phrase, {})
    assert correct["recording@1"] and correct["moment@1"]
    # A correct second occurrence must not conceal a wrong first tap in the same recording.
    wrong = judge(case, early + phrase, {})
    assert wrong["recording@1"] and not wrong["moment@5"]
    assert changes({case: correct}, {case: wrong})["timed"]["moment@5"]["lost"] == [case.query]


def test_repeated_hits_do_not_displace_another_recording(
    api: TestClient, conn: Connection, owner: str
) -> None:
    seed(conn, owner, 37, 41)
    case = example("steamed stencils")
    decoy, target = sorted(hits(api, case.query), reverse=True)
    marks = judge(case, [decoy] * 5 + [target], {})
    assert not marks["recording@1"] and marks["recording@5"]
    assert not marks["moment@1"] and marks["moment@5"]


def test_an_absent_topic_counts_even_one_false_alarm(api: TestClient, conn: Connection, owner: str) -> None:
    case = example("retirement pension audit")
    add(
        conn,
        owner,
        0,
        ["It's a retirement party.", "The pension check arrived.", "We audit the ticket sales."],
    )
    assert judge(case, hits(api, case.query), {}) == {"false_alarm": True}


def test_a_common_word_must_be_audible_in_the_first_fifteen_seconds(
    api: TestClient, conn: Connection, owner: str
) -> None:
    add(
        conn,
        owner,
        0,
        [
            "Listen, do you hear that knocking?",
            "I thought it was the wind.",
            "Where's it coming from?",
            "Door on the left, I think.",
        ],
    )
    case = example("door")
    times = {("door", 0): [15_000]}
    early = judge(case, hits(api, "listen"), times)
    on_time = judge(case, hits(api, case.query), times)
    assert early["recording@1"] and not early["moment@5"]
    assert on_time["recording@1"] and on_time["moment@1"]
