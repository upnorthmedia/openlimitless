"""The owner's words take the place of what was heard, and every word keeps a time to play from.

A transcript that is made again gets them only where the same moment is found, and as the owner wrote them.
"""

import pytest

from wordfob.recordings.rewording import (
    Words,
    compare,
    find_among,
    find_moment,
    heard_as,
    replace_words,
    reword,
    stream,
    streams,
    with_ends_of,
)


def words(*said: tuple[str, int, int]) -> Words:
    return [{"w": word, "s": start, "e": end, "p": 0.8} for word, start, end in said]


LEASE = words(
    ("Call", 1000, 1300),
    ("Onna", 1300, 1700),
    ("about", 1700, 2000),
    ("the", 2000, 2100),
    ("lease.", 2100, 2600),
)


def corrected(heard: str, said: Words, wanted: str) -> tuple[str, list[tuple[str, int, int]]]:
    text, now = reword(heard, said, compare(heard, said, wanted))
    return text, [(word["w"], word["s"], word["e"]) for word in now]


@pytest.mark.parametrize(
    ("wanted", "times"),
    [
        # One word for another has its time. The others keep theirs.
        (
            "Call Anna about the lease.",
            [("Call", 1000, 1300), ("Anna", 1300, 1700), ("about", 1700, 2000), ("the", 2000, 2100),
             ("lease.", 2100, 2600)],
        ),
        # Two words for one share its time by their length.
        (
            "Call Anna Lind about the lease.",
            [("Call", 1000, 1300), ("Anna", 1300, 1500), ("Lind", 1500, 1700), ("about", 1700, 2000),
             ("the", 2000, 2100), ("lease.", 2100, 2600)],
        ),
        # A missing word has no time, so it shares that of the word before it.
        (
            "Call Onna about the new lease.",
            [("Call", 1000, 1300), ("Onna", 1300, 1700), ("about", 1700, 2000), ("the", 2000, 2050),
             ("new", 2050, 2100), ("lease.", 2100, 2600)],
        ),
        (
            "Please call Onna about the lease.",
            [("Please", 1000, 1180), ("call", 1180, 1300), ("Onna", 1300, 1700), ("about", 1700, 2000),
             ("the", 2000, 2100), ("lease.", 2100, 2600)],
        ),
        # A word too many.
        (
            "Call Onna about lease.",
            [("Call", 1000, 1300), ("Onna", 1300, 1700), ("about", 1700, 2100), ("lease.", 2100, 2600)],
        ),
        # Two places in one line.
        (
            "Call Anna about the leash.",
            [("Call", 1000, 1300), ("Anna", 1300, 1700), ("about", 1700, 2000), ("the", 2000, 2100),
             ("leash.", 2100, 2600)],
        ),
        # A line heard wrong from beginning to end.
        ("Paula Anna", [("Paula", 1000, 1888), ("Anna", 1888, 2600)]),
    ],
)  # fmt: skip
def test_corrected_words_have_times(wanted: str, times: list[tuple[str, int, int]]) -> None:
    assert corrected("Call Onna about the lease.", LEASE, wanted) == (wanted, times)


def test_words_without_spaces_between_them_keep_their_times() -> None:
    """Whisper gives Japanese in words, and no space says where one ends."""
    heard = words(("明日", 0, 400), ("東京", 400, 900), ("に", 900, 1000), ("行く", 1000, 1500))
    assert corrected("明日東京に行く。", heard, "明日京都に行く。") == (
        "明日京都に行く。",
        [("明日", 0, 400), ("京都", 400, 900), ("に", 900, 1000), ("行く", 1000, 1500)],
    )


@pytest.mark.parametrize(
    ("heard", "right", "line", "becomes"),
    [
        ("Onna", "Anna", "Onna's lease, and onna.", "Anna's lease, and Anna."),
        # A longer word that only contains it is another word.
        ("on", "in", "Onna is on Monday's list", "Onna is in Monday's list"),
        ("Onna", "Anna", "Donna and Onnamaria", "Donna and Onnamaria"),
        # At the start of a sentence it still has its capital.
        ("lees", "lease", "Lees papers. The lees.", "Lease papers. The lease."),
        ("on a", "Anna", "Ask on  a about it", "Ask Anna about it"),
        # Not by losing the one it is written with.
        ("iphone", "iPhone", "Iphone or iphone", "iPhone or iPhone"),
        ("the eye phone", "the iPhone", "The eye phone", "The iPhone"),
        ("東京", "京都", "明日東京に行く", "明日京都に行く"),
    ],
)
def test_the_same_wrong_word_is_found_in_other_lines(heard: str, right: str, line: str, becomes: str) -> None:
    assert replace_words(line, [(heard, right)]) == becomes


@pytest.mark.parametrize(
    ("wrong", "line", "becomes"),
    [
        # The right words contain the wrong one, and are right already.
        ([("Ann", "Ann-Marie")], "Ann-Marie saw Ann.", "Ann-Marie saw Ann-Marie."),
        ([("Marie", "Ann Marie")], "Ann Marie saw Marie.", "Ann Marie saw Ann Marie."),
        # What the one puts there is not what was heard, so the other leaves it.
        ([("Ann", "Bob"), ("Bob", "Cat")], "Ann saw Bob.", "Bob saw Cat."),
    ],
)
def test_words_that_are_right_already_are_not_replaced(
    wrong: list[tuple[str, str]], line: str, becomes: str
) -> None:
    assert replace_words(line, wrong) == becomes


@pytest.mark.parametrize(
    ("heard", "right", "line", "becomes"),
    [
        # A vowel sign is a part of the word, so the word ends after it: "कीमत" is another word than "की".
        ("की", "थी", "क्या कीमत का", "क्या कीमत का"),
        # Nor does a word begin after one, as at the end of "राकी".
        ("की", "थी", "राम की किताब, राकी की।", "राम थी किताब, राकी थी।"),
        ("அது", "இது", "அதுவும் அது", "அதுவும் இது"),
        # The point of .5 and the minus of -5 are parts of the number.
        (".5", ".6", "Add 1.5 cups, then .5 more.", "Add 1.5 cups, then .6 more."),
        ("5", "6", "Take .5 or -5 of 5.", "Take .5 or -5 of 6."),
        ("-5", "-8", "Rows 10-5 are at -5.", "Rows 10-5 are at -8."),
        # Nor is a number found inside one with a decimal point, on either side of it.
        ("5", "6", "Add 1.5 cups to 5.1, not 5.", "Add 1.5 cups to 5.1, not 6."),
    ],
)
def test_a_wrong_word_is_not_found_inside_a_longer_one(
    heard: str, right: str, line: str, becomes: str
) -> None:
    """A correction of the Hindi word or of a number in one line never offers a wrong change in another."""
    assert replace_words(line, [(heard, right)]) == becomes


def test_only_words_that_were_heard_wrong_are_looked_for_elsewhere() -> None:
    """A word that was missing in one line is not missing wherever the word before it is said."""
    changes = compare("Call Onna about the lease.", LEASE, "Call Anna about the new lease.")
    assert [(change.text, change.replaces) for change in changes] == [("Anna", True), ("the new", False)]


@pytest.mark.parametrize(
    ("heard", "right", "wrong"),
    [
        # What Whisper's tiny model hears in fixtures/moving. Not every "a" is to become "Oskeva".
        ("moving to a scavalain in March", "moving to Oskeva Lane in March", ["a scavalain"]),
        # Each of these is as wrong where it stands alone.
        ("ask Jon Smyth about it", "ask John Smith about it", ["Jon", "Smyth"]),
        # As "on a" for "in an": each shares only its consonant with the right one. A vowel sign counts.
        ("राम को की बात", "राम का के बात", ["को की"]),
    ],
)
def test_words_that_only_together_are_the_wrong_ones_are_looked_for_together(
    heard: str, right: str, wrong: list[str]
) -> None:
    said = words(*((word, at * 300, at * 300 + 300) for at, word in enumerate(heard.split())))
    changes = compare(heard, said, right)
    assert [heard_as(heard, said, change.first, change.last) for change in changes] == wrong


@pytest.mark.parametrize(
    ("was", "became", "now", "becomes"),
    [
        # The owner left the sign alone, so it is as it is heard now.
        ("Onna.", "Anna.", "Donna,", "Anna,"),
        # A sign that the owner wrote, changed or took away.
        ("lease", "lease?", "lease.", "lease?"),
        ("lease.", "lease?", "leash.", "lease?"),
        ("now?", "now", "now?", "now"),
        ("now...", "now.", "now...", "now."),
        ("Coughing,", "Coffee,", "coffee,", "Coffee,"),
        # A vowel sign is a part of the word, and so are the point and the minus of a number.
        ("की,", "थी,", "का", "थी"),
        (".5", ".6", "5", ".6"),
        ("5", "20", ".5,", "20,"),
        ("5", "20", "-5", "20"),
    ],
)
def test_the_owners_words_come_back_as_they_were_written(
    was: str, became: str, now: str, becomes: str
) -> None:
    assert with_ends_of(now, was, became) == becomes


NOW_DONNA = words(("Call", 1100, 1350), ("Donna", 1350, 1800), ("about", 1800, 2050), ("the", 2050, 2200))


@pytest.mark.parametrize(
    ("now", "found"),
    [
        (LEASE, "Onna"),
        # Heard differently this time, between the same two words.
        (NOW_DONNA, "Donna"),
        (words(("Call", 1000, 1200), ("on", 1200, 1400), ("a", 1400, 1650), ("about", 1650, 2000)), "on a"),
        # A neighbor is heard differently too, and the word is the same.
        (words(("Tell", 1000, 1300), ("Onna", 1300, 1700), ("about", 1700, 2000)), "Onna"),
        # Heard right by now.
        (words(("Tell", 1000, 1300), ("Anna", 1300, 1700), ("a", 1700, 1800), ("lot", 1800, 2000)), "Anna"),
        # Neither the word nor both neighbors.
        (words(("Colonna", 1000, 1700), ("about", 1700, 2000), ("the", 2000, 2100)), None),
        # More is heard in that time now, and that stays.
        (
            words(("Call", 1000, 1300), ("Anna", 1300, 1600), ("later", 1600, 1900), ("about", 1900, 2200)),
            "Anna",
        ),
        (
            words(("Call", 1000, 1300), ("Onna", 1300, 1600), ("later", 1600, 1900), ("about", 1900, 2200)),
            "Onna",
        ),
        # The same two words around another one, right after it.
        (
            words(("Onna", 1300, 1700), ("call", 1700, 1800), ("you", 1800, 2000), ("about", 2000, 2200)),
            "Onna",
        ),
        # Which of the two was heard as "Onna" then, nobody can tell.
        (
            words(("Call", 1000, 1300), ("Donna", 1300, 1700), ("later", 1700, 2100), ("about", 2100, 2400)),
            None,
        ),
        # The word before it is said twice.
        (
            words(("Call", 900, 1100), ("call", 1100, 1300), ("Una", 1300, 1700), ("about", 1700, 2000)),
            "Una",
        ),
        # The same words, at another time.
        (words(("Call", 21_000, 21_300), ("Onna", 21_300, 21_700), ("about", 21_700, 22_000)), None),
        # So much is heard between the two words now that it cannot all be one name.
        (
            words(("Call", 100, 300), ("me", 300, 500), ("some", 500, 900), ("time", 900, 1300),
                  ("Una", 1300, 1700), ("about", 1700, 2000)),
            None,
        ),
        ([], None),
    ],
)  # fmt: skip
def test_the_moment_is_found_again(now: Words, found: str | None) -> None:
    moment = find_moment(stream([now]), 1300, 1700, "Onna", "Anna", "Call", "about")
    assert (moment and " ".join(word.text for word in moment)) == found


def test_an_added_word_is_not_added_twice() -> None:
    """The engine hears it by itself now, and what was heard then is a part of that."""
    now = words(("over", 1700, 2000), ("the", 2000, 2050), ("new", 2050, 2200), ("lees.", 2200, 2600))
    moment = find_moment(stream([now]), 2000, 2100, "the", "the new", "about", "lease.")
    assert [word.text for word in moment] == ["the", "new"]


@pytest.mark.parametrize(
    ("now", "found"),
    [
        (words(("Call", 1000, 1300), ("Al", 1300, 1700), ("Alan", 1700, 2000), ("about", 2000, 2300)), 1),
        (words(("Call", 1000, 1300), ("Alan", 1300, 1700), ("Al", 1700, 2000), ("about", 2000, 2300)), 1),
        (words(("Call", 700, 1000), ("Alan", 1000, 1300), ("Al", 1300, 1700), ("about", 1700, 2000)), 2),
    ],
)
def test_of_the_wrong_word_and_the_right_one_it_is_the_one_said_then(now: Words, found: int) -> None:
    [word] = find_moment(stream([now]), 1300, 1700, "Alan", "Al", "Call", "about")
    assert word.number == found


def test_of_two_lines_said_at_once_it_is_the_one_with_the_same_words_beside_it() -> None:
    """Engines hear two people who talk at once as lines that begin together."""
    lines = [
        words(("Onna", 1000, 1400)),
        words(("Onna", 1000, 1400), ("knows", 1400, 1800)),
    ]
    first = find_moment(stream(lines), 1000, 1400, "Onna", "Anna", "", "Onna")
    second = find_moment(stream(lines), 1000, 1400, "Onna", "Anna", "Onna", "knows")
    assert ([word.line for word in first], [word.line for word in second]) == ([0], [1])
    # The words beside them are others now, and nothing else tells the two apart.
    assert find_moment(stream(lines), 1000, 1400, "Onna", "Anna", "Ask", "now") is None


def test_what_two_people_said_at_once_is_not_one_moment() -> None:
    """The first line goes on for a moment after both words."""
    lines = [
        words(("Call", 1000, 1300), ("Una", 1300, 1700), ("then", 1700, 1900)),
        words(("I", 1200, 1300), ("know", 1300, 1700), ("about", 1700, 2000)),
    ]
    assert find_moment(stream(lines), 1300, 1700, "Onna", "Anna", "Call", "about") is None


@pytest.mark.parametrize(("then", "found"), [("red", ["red"]), ("rod", None)])
def test_a_correction_is_never_for_what_somebody_else_says_meanwhile(
    then: str, found: list[str] | None
) -> None:
    """The word was a line of its own, as the other person's is by now. When neither is what was heard,
    nothing says which of them it was for."""
    lines = [words(("the", 600, 1000), (then, 1000, 1400), ("car", 1400, 1800)), words(("yes", 1000, 1400))]
    moment = find_among(streams(lines, [0, 1]), 1000, 1400, "red", "blue", "", "")
    assert (moment and [word.text for word in moment]) == found


@pytest.mark.parametrize(
    ("before", "end_ms"), [("Call", 1120), ("2", 1020)], ids=["a word", "a word without length"]
)
def test_the_words_beside_a_correction_are_not_those_of_somebody_who_talks_during_it(
    before: str, end_ms: int
) -> None:
    """The other line begins after the last word of this one does, and is said during it."""
    lines = [words(("Ann", 1000, 1400)), words((before, 1020, end_ms), ("Bob", end_ms, 1400))]
    [word] = find_among(streams(lines, [0, 1]), 1000, 1400, "Ann", "Anne", before, "")
    assert word.text == "Ann"


def test_a_short_wrong_word_is_not_taken_for_the_same_word_beside_it() -> None:
    now = words(("Call", 1000, 1300), ("Una", 1300, 1500), ("about", 1500, 1600), ("a", 1600, 1700))
    moment = find_moment(stream([now]), 1300, 1500, "a", "Anna", "Call", "about")
    assert [word.text for word in moment] == ["Una"]


CALL = ("Call", 1000, 1300)
AL = ("Al", 1300, 1700)
LATER = ("later", 1700, 2300)


@pytest.mark.parametrize(
    ("was", "became", "beside", "now", "found"),
    [
        # The word after it only completes the wrong one, and was said later.
        ("Alan", "Al", ("Call", "later"), [CALL, AL, ("an", 1700, 1900), ("hour", 1900, 2300)], "Al"),
        ("Alan", "Al", ("Call", "later"), [CALL, AL, ("an", 1700, 1900), ("later", 1900, 2300)], "Al"),
        ("Alan", "Al", ("Call", "later"), [CALL, AL, ("an", 1700, 1700), ("later", 1700, 2300)], "Al"),
        # As many words with the same letters as then, but not the same words.
        ("a nice", "an", ("Take", "axe"),
         [("Take", 1000, 1300), ("an", 1300, 1700), ("ice", 1700, 1700), ("axe", 1700, 2100)], None),
        # Without spaces nobody knows where a word began then, so it is the same as long as the letters are.
        ("新東京", "東京", ("は", "に"),
         [("は", 1000, 1300), ("新東", 1300, 1700), ("京", 1700, 1700), ("に", 1700, 2100)], "新東 京"),
        # Both were said then, so the one word is heard as two now.
        ("Alan", "Al", ("Call", "later"),
         [CALL, ("Al", 1300, 1500), ("an", 1500, 1700), ("hour", 1700, 2000)], "Al an"),
        # Neither the wrong word nor the right one, and what comes after the first half of it stays.
        ("Alan", "Bob", ("Call", "later"), [CALL, AL, ("an", 1700, 1900), ("hour", 1900, 2300)], None),
        ("Alan", "Bob", ("Call", "later"),
         [CALL, ("Al", 1300, 1650), ("an", 1650, 1900), ("hour", 1900, 2300)], None),
        ("Alan", "Bob", ("Call", "an"),
         [CALL, ("Al", 1300, 1600), ("an", 1600, 1700), ("hour", 1700, 2300)], "Al"),
        # Heard exactly as then, with what completes the right word after it then too.
        ("Al", "Alan", ("Call", "an"), [CALL, AL, ("an", 1700, 1900), ("hour", 1900, 2300)], "Al"),
        # Whether it is the end of the right word nobody can tell, and it is not to be there twice.
        ("Al", "Alan", ("Call", "later"), [CALL, AL, ("an", 1700, 1900), ("hour", 1900, 2300)], None),
        ("Al", "Alan", ("Call", "later"), [CALL, AL, ("an", 1700, 1900), ("later", 1900, 2300)], None),
        ("Al", "Alan", ("Call", "later"),
         [CALL, ("Al", 1300, 1550), ("an", 1550, 1750), ("later", 1750, 2300)], "Al an"),
        ("one", "someone", ("Call", "later"),
         [("Call", 800, 1000), ("some", 1000, 1300), ("one", 1300, 1700), ("later", 1700, 2000)], None),
        # Another word instead, and one after it that nobody heard then.
        ("Onna", "Anna", ("Call", "about"),
         [CALL, ("Una", 1300, 1700), ("today", 1700, 1880), ("about", 1880, 2300)], None),
        # A word that was too many is heard again, a bit later than then.
        ("about the", "about", ("talk", "lease"),
         [("talk", 1000, 1300), ("about", 1300, 1680), ("the", 1680, 1750), ("a", 1750, 1800)], "about the"),
        # It is not heard again. The one that is there now is the one that stood after it.
        ("about the", "about", ("talk", "the"),
         [("talk", 1000, 1300), ("about", 1300, 1600), ("the", 1600, 1700), ("lease", 1700, 2100)], "about"),
        ("about the", "about", ("talk", "the"),
         [("tell", 1000, 1300), ("about", 1300, 1600), ("the", 1600, 1700), ("lease", 1700, 2100)], "about"),
        ("about the", "about", ("talk", "the"),
         [("talk", 1000, 1300), ("about", 1300, 1700), ("the", 1700, 1800), ("the", 1800, 1900)], "about"),
        # It is, and so is the other.
        ("about the", "about", ("talk", "the"),
         [("talk", 1000, 1300), ("about", 1300, 1600), ("the", 1600, 1690), ("the", 1690, 1800)],
         "about the"),
        # The right word that follows was there before the owner wrote it once more.
        ("Ann", "Ann Marie", ("Call", "Marie"), [CALL, ("Ann", 1300, 1700), ("Marie", 1700, 2000)], "Ann"),
        # Another word is heard after the right one now, and stays.
        ("Alan", "Bob", ("Call", "later"),
         [CALL, ("Bob", 1300, 1500), ("Lynn", 1500, 1700), ("later", 1700, 2000)], "Bob"),
        # The word that was too many is heard as another one now, if it is that one.
        ("about the", "about", ("talk", "lease"),
         [("talk", 1000, 1300), ("about", 1300, 1550), ("a", 1550, 1700), ("lease", 1700, 2100)], "about a"),
        ("about the", "about", ("talk", "lease"),
         [("talk", 1000, 1300), ("about", 1300, 1550), ("a", 1550, 1700), ("leash", 1700, 2100)], None),
        ("about the", "about", ("talk", "a"),
         [("talk", 1000, 1300), ("about", 1300, 1550), ("a", 1550, 1700), ("a", 1700, 1800)], "about a"),
        # Another vowel sign makes another word, which does not count as heard again beside other words.
        ("की", "थी", ("Call", "later"), [CALL, ("का", 1300, 1700), ("hour", 1700, 2300)], None),
        # One other word instead, which takes much longer to say.
        ("Onna", "Anna", ("Call", "about"),
         [CALL, ("Unfortunately", 1300, 2100), ("about", 2100, 2400)], None),
    ],
)  # fmt: skip
def test_only_what_was_said_at_the_moment_is_taken_for_it(
    was: str, became: str, beside: tuple[str, str], now: list[tuple[str, int, int]], found: str | None
) -> None:
    """The words before and after it can say a part of what was wrong or right."""
    moment = find_moment(stream([words(*now)]), 1300, 1700, was, became, *beside)
    assert (moment and " ".join(word.text for word in moment)) == found


@pytest.mark.parametrize(
    ("time", "was", "became", "now", "found"),
    [
        # As many words with the same letters, between the same two, but not the same words.
        ((1300, 1700), "a nice", "an", [CALL, ("an", 1300, 1700), ("ice", 1699, 1699), LATER], None),
        ((1300, 1700), "a nice", "an", [CALL, ("an", 1300, 1300), ("ice", 1300, 1300), LATER], None),
        ((1300, 1300), "a nice", "an", [CALL, ("an", 1300, 1300), ("ice", 1300, 1300), LATER], None),
        ((1300, 1300), "a nice", "an", [CALL, ("an", 1290, 1310), ("ice", 1300, 1320), LATER], None),
        # Another word that stands where it stood.
        ((1300, 1300), "Onna", "Anna", [CALL, ("Una", 1300, 1300), LATER], None),
        # Another number, for the wrong one and for the right one, also where it is looked for again.
        ((1300, 1700), "15", "20", [CALL, ("1.5", 1400, 1400), LATER], None),
        ((1400, 1400), "15", "20", [CALL, ("1.5", 1400, 1400), LATER], None),
        ((1300, 1700), "50", "15", [CALL, ("1.5", 1400, 1400), LATER], None),
        ((1300, 1700), "1.5", "2.5", [CALL, ("1.5,", 1400, 1400), LATER], "1.5,"),
        ((1300, 1700), "5", "20", [CALL, (".5", 1400, 1400), LATER], None),
        ((1300, 1700), ".5", ".6", [CALL, ("5", 1400, 1400), LATER], None),
        ((1300, 1700), "5", "20", [CALL, ("-5", 1400, 1400), LATER], None),
        ((1300, 1700), "15", "20", [CALL, ("15%", 1400, 1400), LATER], None),
        # Another vowel sign, where words have a space between them and where they have none.
        ((1300, 1700), "की", "थी", [CALL, ("का", 1400, 1400), LATER], None),
        ((1300, 1700), "की", "थी", [CALL, ("की।", 1400, 1400), LATER], "की।"),
        ((1300, 1700), "ที", "มี", [CALL, ("ทู", 1400, 1400), LATER], None),
        # The word that was too many can be this one.
        ((1300, 1700), "about the", "about", [CALL, ("about", 1300, 1700), ("a", 1699, 1699), LATER], None),
        # The owner's word, heard right.
        ((1300, 1300), "Onna", "Anna", [CALL, ("Anna", 1300, 1300), LATER], "Anna"),
        # The same words, also with another word after them.
        ((1300, 1300), "a nice", "an", [CALL, ("a", 1300, 1300), ("nice", 1300, 1300), LATER], "a nice"),
        ((1300, 1700), "a nice", "an", [CALL, ("a", 1300, 1700), ("nice", 1699, 1699), LATER], "a nice"),
        ((1300, 1700), "a nice", "an", [CALL, ("a", 1300, 1400), ("nice", 1690, 1690), ("hour", 1700, 1900)],
         "a nice"),
    ],
)  # fmt: skip
def test_a_word_that_took_no_time_is_from_then_only_if_it_is_the_same(
    time: tuple[int, int], was: str, became: str, now: list[tuple[str, int, int]], found: str | None
) -> None:
    """An engine can say that a word ends where it begins, and then nobody knows how long it was said."""
    moment = find_moment(stream([words(*now)]), *time, was, became, "Call", "later")
    assert (moment and " ".join(word.text for word in moment)) == found


@pytest.mark.parametrize(
    ("time", "beside", "now", "found"),
    [
        # The first of two ends where the second began, which is another word now.
        ((1110, 1270), ("Alan", "new"), [("Alan", 1000, 1110), ("Al", 1110, 1270), ("knew", 1270, 1500)],
         None),
        # Even between the same two words.
        ((1300, 1400), ("Call", "about"), [("Call", 1000, 1150), ("Alan", 1150, 1300), ("about", 1300, 1600)],
         None),
        ((1300, 1400), ("Call", "about"), [("Call", 1000, 1150), ("Alan", 1150, 1310), ("about", 1310, 1600)],
         "Alan"),
        # Mostly before it, with other words beside it now.
        ((1300, 1700), ("Call", "about"), [("Tell", 700, 1000), ("Alan", 1000, 1350), ("a", 1350, 1700)],
         None),
        # Another engine lets the word go on over the pause before it.
        ((1300, 1400), ("Call", "about"), [("Tell", 500, 800), ("Alan", 800, 1400), ("about", 1400, 1700)],
         "Alan"),
        ((1300, 1400), ("Call", "about"), [("Tell", 500, 800), ("Alan", 800, 1400), ("a", 1400, 1700)],
         None),
        # One was said then, and the other stands where it stood.
        ((1300, 1400), ("Call", "about"),
         [("Alan", 1290, 1390), ("Call", 1390, 1420), ("Alan", 1420, 1500), ("about", 1500, 1700)], None),
        ((1300, 1400), ("Call", "about"),
         [("Alan", 1300, 1400), ("Call", 1400, 1420), ("Alan", 1420, 1500), ("about", 1500, 1700)], None),
        # That one is somewhere else.
        ((1300, 1700), ("Call", "about"),
         [("Alan", 1300, 1700), ("Call", 1700, 1900), ("Alan", 1900, 2200), ("about", 2200, 2500)], "Alan"),
        # The word before it says the same, and most of it is said in that time now.
        ((1300, 1700), ("Alan", "about"),
         [("Alan", 1110, 1510), ("Allen", 1300, 1700), ("about", 1700, 2000)], "Allen"),
        # Another one that begins with it says the same, and both of them are between those two words as well.
        ((1163, 1554), ("Alan", "about"),
         [("Alan", 1143, 1163), ("Alan", 1163, 1208), ("Hal", 1163, 1554), ("about", 1554, 1900)], "Hal"),
        # What is between the same two words is far too short to be it.
        ((1300, 1700), ("Alan", "about"),
         [("Allen", 1000, 1300), ("Alan", 1300, 1660), ("a", 1660, 1700), ("about", 1700, 2000)], "Alan"),
        # Somebody else said the wrong word a bit sooner, and another word comes after it.
        ((1300, 1700), ("Call", "about"),
         [("Alan", 1110, 1510), ("Bob", 1320, 1700), ("about", 1700, 2000)], "Bob"),
        # Said twice in that time, and both are as likely.
        ((1300, 2300), ("Call", "about"),
         [("Call", 1000, 1300), ("Alan", 1300, 1800), ("Alan", 1800, 2300), ("about", 2300, 2600)], None),
    ],
)  # fmt: skip
def test_a_correction_belongs_to_what_was_said_in_its_time(
    time: tuple[int, int], beside: tuple[str, str], now: list[tuple[str, int, int]], found: str | None
) -> None:
    moment = find_moment(stream([words(*now)]), *time, "Alan", "Bob", *beside)
    assert (moment and " ".join(word.text for word in moment)) == found
