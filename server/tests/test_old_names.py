"""A server from before the project was called Wordfob keeps its settings (the rename's brief: "Existing
servers must start after an upgrade with their old .env: read an old setting when the new one is absent,
and say so"), and nothing else has the first name any more."""

import subprocess

import pytest
from conftest import ADDRESS, ROOT, Command

from wordfob import old_names


def test_old_settings_count_under_their_new_names_and_the_log_says_so(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # As the first server/scripts/setup wrote them, with a model that somebody added.
    environment = {
        "OPENLIMITLESS_PORT": "9000",
        "OPENLIMITLESS_SERVER_NAME": "Attic",
        "OPENLIMITLESS_AI_KEY": "a secret",
        "POSTGRES_PASSWORD": "another",
    }
    old_names.take_over(environment)
    assert environment["WORDFOB_PORT"] == "9000"
    assert environment["WORDFOB_SERVER_NAME"] == "Attic"
    assert environment["WORDFOB_AI_KEY"] == "a secret"
    assert "OPENLIMITLESS_AI_KEY is now WORDFOB_AI_KEY" in caplog.text
    assert "secret" not in caplog.text


def test_a_new_setting_counts_before_the_old_one_even_when_it_is_empty(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # An empty provider is a hosted model that somebody turned off: the old one would send words to it.
    environment = {"OPENLIMITLESS_AI_PROVIDER": "hosted", "WORDFOB_AI_PROVIDER": ""}
    old_names.take_over(environment)
    assert environment["WORDFOB_AI_PROVIDER"] == ""
    assert not caplog.records


def test_a_server_that_nobody_named_gets_the_new_name() -> None:
    environment = {"OPENLIMITLESS_SERVER_NAME": "OpenLimitless"}
    old_names.take_over(environment)
    assert "WORDFOB_SERVER_NAME" not in environment


def test_every_command_reads_the_old_settings(command: Command, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WORDFOB_PUBLIC_URL")
    monkeypatch.setenv("OPENLIMITLESS_PUBLIC_URL", ADDRESS)
    assert f"\n{ADDRESS}/pair?code=" in command("pair")


def test_the_first_name_is_only_where_it_has_to_be() -> None:
    """The rename's brief: "no line with the old name is left except a listed few". A branch from before
    the rename brings it back, until somebody runs the script on it."""
    left = subprocess.run([ROOT / "scripts/rename-to-wordfob", "--check"], capture_output=True, text=True)
    assert left.returncode == 0, left.stdout
