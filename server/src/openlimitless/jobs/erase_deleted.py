"""Erases what someone deleted, once it can no longer be undone.

Payload: deletion_id. The pages and all that was made from them go in one transaction, then the audio,
which is not in the database. Only after both were looked for and not found is the deletion called erased.
A run that stops anywhere before that does all of it again.
"""

from openlimitless import deletions, erasing, people
from openlimitless.db import Connection
from openlimitless.derive_queue import is_deriving
from openlimitless.queue import FIRST_RETRY, LONGEST_RETRY, Job
from openlimitless.recordings.store import source_of


def run(conn: Connection, job: Job) -> None:
    deletion = deletions.find(conn, job.owner_id, job.payload["deletion_id"])
    if not deletion:
        return
    source = source_of(deletion)
    pages = (deletion["first_page"], deletion["last_page"])
    with erasing.alone(conn, source):
        with conn.transaction():
            people.lock(conn, job.owner_id)
            wait = conn.execute(
                """
                SELECT erase_after - clock_timestamp() AS wait FROM deletion
                WHERE owner_id = %s AND id = %s AND undone_at IS NULL
                """,
                [job.owner_id, deletion["id"]],
            ).fetchone()
            if not wait:
                return
            if wait["wait"].total_seconds() > 0:
                deletions.queue_erasing(conn, job.owner_id, deletion["id"], wait["wait"])
                return
            if erasing.is_yet_to_be_cut(conn, source, *pages) and is_deriving(conn, **vars(source)):
                # The recording is what the names in the rest of it are taken from. With several workers this
                # job can come before the one that does that.
                deletions.queue_erasing(conn, job.owner_id, deletion["id"], FIRST_RETRY)
                return
            erasing.erase_rows(conn, source, *pages)
        erasing.erase_audio(conn, source)
        people.lock(conn, job.owner_id)
        erasing.note_erased(conn, source, *pages)


def gave_up(conn: Connection, job: Job, error: str) -> None:
    """Tried for as long as it takes: a bucket can be away for days, and nobody else would ask again."""
    deletions.queue_erasing(conn, job.owner_id, job.payload["deletion_id"], LONGEST_RETRY)
