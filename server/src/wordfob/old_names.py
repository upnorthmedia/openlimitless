"""What this server called things before its name was Wordfob, for whatever still has the first name:
an .env, a backup, a signed-in browser. Nothing new gets it."""

import logging
from collections.abc import MutableMapping

log = logging.getLogger("wordfob.old_names")

COOKIE = "__Host-openlimitless"
BACKUP = "openlimitless"
_IMAGE = "/openlimitless:"
_SETTING, _NEW_SETTING = "OPENLIMITLESS_", "WORDFOB_"
# The old server/scripts/setup wrote this by itself, so nobody chose it.
_UNCHOSEN = ("OPENLIMITLESS_SERVER_NAME", "OpenLimitless")

GOING_BACK = (
    "That version is from before this server was called Wordfob. It reads only settings whose names start\n"
    "with OPENLIMITLESS_, so change back any you renamed in .env. Its commands start with openlimitless."
)


def take_over(environment: MutableMapping[str, str]) -> None:
    """Gives each setting its new name where only the old one is there, and says so.

    A new one counts even when it is empty: that can be how someone turned a hosted model off.
    """
    taken = {}
    for old in sorted(environment):
        new = old.replace(_SETTING, _NEW_SETTING, 1)
        if old.startswith(_SETTING) and new not in environment and (old, environment[old]) != _UNCHOSEN:
            taken[old] = new
    for old, new in taken.items():
        environment[new] = environment[old]
    if taken:
        log.warning(
            "These settings have a new name, and the old one still works: %s",
            ", ".join(f"{old} is now {new}" for old, new in taken.items()),
        )


def is_from_before(image: str) -> bool:
    """Whether a version knows only the old names. The later ones are published under the new name."""
    return _IMAGE in image
