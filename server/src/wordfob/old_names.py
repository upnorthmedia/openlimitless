"""What this server called things before its name was Wordfob, for whatever still has the first name:
an .env, a backup, a signed-in browser. Nothing new gets it."""

import logging
import os
from collections.abc import Mapping, MutableMapping

log = logging.getLogger("wordfob.old_names")

COOKIE = "__Host-openlimitless"
BACKUP = "openlimitless"
# What Compose calls a server whose folder still has the first name.
PROJECT = "openlimitless"
_IMAGE = "/openlimitless:"
_SETTING, _NEW_SETTING = "OPENLIMITLESS_", "WORDFOB_"
# Only compose.yaml sets this one, the new file under both names.
PASSWORD_FILE, _NEW_PASSWORD_FILE = "OPENLIMITLESS_DATABASE_PASSWORD_FILE", "WORDFOB_DATABASE_PASSWORD_FILE"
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
        if not old.startswith(_SETTING) or old == PASSWORD_FILE or new in environment:
            continue
        if (old, environment[old]) != _UNCHOSEN:
            taken[old] = new
    for old, new in taken.items():
        environment[new] = environment[old]
    if _is_in_an_old_compose_file(environment):
        # That file reads only the old names. Someone who changed one now would lose the setting.
        log.warning(
            "This server's compose.yaml is from before the name Wordfob. It still works, but the image name "
            "in it will stop getting new versions. Get the new file with: git pull"
        )
    elif taken:
        log.warning(
            "These settings have a new name, and the old one still works: %s",
            ", ".join(f"{old} is now {new}" for old, new in taken.items()),
        )


def image_setting() -> str:
    """What keeps a server to one version, in the compose.yaml that it runs with."""
    return "OPENLIMITLESS_IMAGE" if _is_in_an_old_compose_file(os.environ) else "WORDFOB_IMAGE"


def _is_in_an_old_compose_file(environment: Mapping[str, str]) -> bool:
    return PASSWORD_FILE in environment and _NEW_PASSWORD_FILE not in environment


def is_from_before(image: str) -> bool:
    """Whether a version knows only the old names. The later ones are published under the new name."""
    return _IMAGE in image
