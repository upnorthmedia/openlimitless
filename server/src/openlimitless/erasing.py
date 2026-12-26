"""Removes what was deleted once it can no longer be undone, and keeps it from coming back.

What is made from pages is written by derive_recordings and by whoever asks for a missing audio file. The
first holds a lock from reading the pages until its recordings are saved, and erasing waits for that lock
and then has it alone. So nothing made from pages that are being erased is written after them.

A backup still holds what was deleted since it was made. carry_over() applies the live database's list to
it before anyone can connect.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg import sql

from openlimitless.db import Connection
from openlimitless.deletions import (
    NEXT_CHANGE,
    OVERLAPS,
    SAME_SOURCE,
    hidden_summaries,
    leave_out_of_recaps,
    queue_erasing,
)
from openlimitless.derive_queue import queue_derive
from openlimitless.migrate import applied, migrations
from openlimitless.queue import enqueue
from openlimitless.recordings.audio_storage import every_storage, others
from openlimitless.recordings.shown import SHOWN_RECORDING
from openlimitless.recordings.store import Source, audio_path, source_of

# Any number works, as long as nothing else takes locks under it.
_LOCK = 0x4F4C4552
_MIGRATION = 12
_RECORDINGS_TO_LEARN_FROM = 5


@contextmanager
def making(conn: Connection, source: Source) -> Iterator[None]:
    """Keeps a source from being erased until what the caller makes from its pages has been committed."""
    with _locked(conn, source, "_shared"):
        yield


@contextmanager
def alone(conn: Connection, source: Source) -> Iterator[None]:
    """Waits for whoever makes something from a source's pages, and keeps them out."""
    with _locked(conn, source, ""):
        yield


@contextmanager
def _locked(conn: Connection, source: Source, how: str) -> Iterator[None]:
    key = [_LOCK, source.folder]
    try:
        conn.execute(f"SELECT pg_advisory_lock{how}(%s, hashtext(%s))", key)
        conn.commit()
        yield
        # The caller's last writes are committed after this ends. This second hold ends with that commit.
        conn.execute(f"SELECT pg_advisory_xact_lock{how}(%s, hashtext(%s))", key)
        conn.execute(f"SELECT pg_advisory_unlock{how}(%s, hashtext(%s))", key)
    except BaseException:
        # The lock goes with the connection. Giving it back takes one that still works, and after an
        # error, or a signal in the middle of a query, this one may not.
        conn.close()
        raise


def erase_rows(conn: Connection, source: Source, first_page: int, last_page: int) -> int:
    """Removes these pages, in every copy, and all that was made from them. Returns how many rows went.

    A recording that reaches past them goes too, and is made again from the pages it has left. A restored
    database can be an older version's, without some of the tables.
    """
    pages = vars(source) | {"first_page": first_page, "last_page": last_page}
    owner_id = source.owner_id
    recordings = _ids(conn, f"SELECT id FROM recording WHERE {SAME_SOURCE} AND {OVERLAPS}", pages)
    of = "owner_id = %(owner_id)s AND"
    made = {"owner_id": owner_id, "recordings": recordings}
    made["transcripts"] = _ids(
        conn, f"SELECT id FROM transcript WHERE {of} recording_id = ANY(%(recordings)s)", made
    )
    summaries, heard = [], []
    if _has(conn, "summary"):
        summaries = _ids(
            conn, f"SELECT id FROM summary WHERE {of} transcript_id = ANY(%(transcripts)s)", made
        )
    if _has(conn, "person", "voice"):
        heard = _ids(
            conn,
            f"""
            SELECT id FROM person WHERE {of} name IS NOT NULL
                AND id IN (SELECT person_id FROM segment WHERE {of} transcript_id = ANY(%(transcripts)s))
            """,
            made,
        )
    # Transcripts and what was made from them go with their recording. It comes first, because that is
    # the order in which other jobs take these rows.
    gone = conn.execute(f"DELETE FROM recording WHERE {of} id = ANY(%(recordings)s)", made).rowcount
    gone += conn.execute(
        f"DELETE FROM page WHERE {SAME_SOURCE} AND page_index BETWEEN %(first_page)s AND %(last_page)s", pages
    ).rowcount
    # What a job said when it failed can quote what it worked on.
    conn.execute(
        f"""
        DELETE FROM job WHERE {of} (
            payload->>'recording_id' = ANY(%(recordings)s::uuid[]::text[])
            OR payload->>'transcript_id' = ANY(%(transcripts)s::uuid[]::text[]))
        """,
        made,
    )
    if _has(conn, "recap"):
        leave_out_of_recaps(conn, owner_id, summaries)
    if heard:
        _learn_voices_again(conn, owner_id, heard)
    queue_derive(conn, **vars(source))
    return gone


def _ids(conn: Connection, query: str, values: dict[str, Any]) -> list[UUID]:
    return [row["id"] for row in conn.execute(query, values)]


def _learn_voices_again(conn: Connection, owner_id: str, person_ids: list[UUID]) -> None:
    """Has what these people sound like made again, from recordings that are left.

    It is a sum of what was heard, so what came from one recording cannot be taken out of it.
    """
    conn.execute(
        "UPDATE person SET voice = NULL, voice_model = NULL WHERE owner_id = %s AND id = ANY(%s)",
        [owner_id, person_ids],
    )
    # Those with the most speech will do. Someone can be in thousands.
    left = conn.execute(
        f"""
        SELECT person_id::text, recording_id::text, speaker FROM (
            SELECT person_id, recording_id, speaker, row_number() OVER (
                PARTITION BY person_id ORDER BY sum(end_ms - start_ms) DESC, recording_id) AS place
            FROM segment JOIN transcript ON transcript.owner_id = segment.owner_id
                AND transcript.id = transcript_id
            JOIN {SHOWN_RECORDING} ON recording.owner_id = transcript.owner_id AND recording.id = recording_id
            WHERE segment.owner_id = %s AND person_id = ANY(%s) AND speaker IS NOT NULL
            GROUP BY person_id, recording_id, speaker) AS heard
        WHERE place <= %s
        """,
        [owner_id, person_ids, _RECORDINGS_TO_LEARN_FROM],
    ).fetchall()
    for row in left:
        enqueue(conn, owner_id, "learn_voice", row, dedup_key=f"{row['recording_id']}/{row['speaker']}")


def erase_audio(conn: Connection, source: Source) -> None:
    """Removes every audio file of a source but those its recordings have now.

    A file is named after its first page and its content, so its name does not say which pages are in it.
    Raises Unavailable if a storage cannot be reached.
    """
    rows = conn.execute(f"SELECT first_page, content_sha256 FROM recording WHERE {SAME_SOURCE}", vars(source))
    keep = {audio_path(source, row["first_page"], row["content_sha256"]) for row in rows}
    for storage in every_storage():
        storage.erase(source.folder, keep)
        if others(storage.files(source.folder), keep):
            raise RuntimeError("Some of the audio that was deleted is still there")


def note_erased(conn: Connection, source: Source, first_page: int, last_page: int, came_back: bool) -> None:
    """Records that nothing of these pages is left, after looking. Raises if something is."""
    pages = vars(source) | {"first_page": first_page, "last_page": last_page, "came_back": came_back}
    left = conn.execute(
        f"""
        SELECT EXISTS (SELECT FROM recording WHERE {SAME_SOURCE} AND {OVERLAPS}) OR EXISTS (
            SELECT FROM page WHERE {SAME_SOURCE} AND page_index BETWEEN %(first_page)s AND %(last_page)s
        ) AS found
        """,
        pages,
    ).fetchone()
    if left["found"]:
        raise RuntimeError("Some of what was deleted is still there")
    # Another phone can have deleted the same recording. Nothing of that is left either.
    done = conn.execute(
        f"""
        SELECT id FROM deletion WHERE {SAME_SOURCE} AND undone_at IS NULL AND scope = 'all'
            AND first_page >= %(first_page)s AND last_page <= %(last_page)s
            AND (erased_at IS NULL OR %(came_back)s)
        """,
        pages,
    ).fetchall()
    for row in done:
        conn.execute(
            f"""
            UPDATE deletion SET erased_at = now(), erase_after = least(erase_after, now()),
                change = {NEXT_CHANGE}
            WHERE owner_id = %(owner_id)s AND id = %(id)s
            """,
            {"owner_id": source.owner_id, "id": row["id"]},
        )


def catch_up(conn: Connection) -> None:
    """Queues the erasing of all that is waiting for it, and of what an older version let back in."""
    rows = conn.execute(
        """
        SELECT owner_id::text, id, greatest(erase_after - now(), interval '0') AS wait FROM deletion
        WHERE undone_at IS NULL AND scope = 'all' AND (erased_at IS NULL OR EXISTS (
            SELECT FROM page WHERE page.owner_id = deletion.owner_id
                AND page.pendant_id = deletion.pendant_id
                AND page.storage_instance = deletion.storage_instance
                AND page_index BETWEEN first_page AND last_page))
        """
    ).fetchall()
    for row in rows:
        queue_erasing(conn, **row)


def carry_over(restored: Connection, live: Connection) -> None:
    """Applies to a restored database what was deleted, and who was removed, since its backup was made.

    What can still be undone stays in it, hidden. A version from before the list cannot hide it, so there
    it goes at once. That version keeps the list all the same, for the next update.
    """
    if not _has(live, "deletion"):
        return
    listed = live.execute("SELECT * FROM deletion ORDER BY owner_id, change").fetchall()
    removed = live.execute("SELECT * FROM removed_person").fetchall()
    if not listed and not removed:
        return
    knows_the_list = _knows_the_list(restored)
    if not knows_the_list:
        restored.execute(migrations()[_MIGRATION])
    # On a new computer the live database has an owner of its own, whose list says nothing about these.
    owners = {row["id"] for row in restored.execute("SELECT id FROM owner")}
    devices = {row["id"] for row in restored.execute("SELECT id FROM device")}
    listed = [
        row | {"asked_by": row["asked_by"] if row["asked_by"] in devices else None}
        for row in listed
        if row["owner_id"] in owners
    ]
    _put(restored, "deletion", listed)
    _put(restored, "removed_person", [row for row in removed if row["owner_id"] in owners])
    # Phones start the list from its beginning after a restore. Both databases may have counted on.
    restored.execute(
        """
        UPDATE deletion SET change = place FROM (
            SELECT owner_id, id, row_number() OVER (PARTITION BY owner_id ORDER BY change, id) AS place
            FROM deletion) AS ordered
        WHERE deletion.owner_id = ordered.owner_id AND deletion.id = ordered.id
        """
    )
    restored.execute(
        """
        DELETE FROM person USING removed_person
        WHERE person.owner_id = removed_person.owner_id AND person.id = person_id
        """
    )
    gone = restored.execute(
        """
        SELECT * FROM deletion WHERE undone_at IS NULL AND scope = 'all' AND (erase_after <= now() OR NOT %s)
        """,
        [knows_the_list],
    ).fetchall()
    for row in gone:
        erase_rows(restored, source_of(row), row["first_page"], row["last_page"])
    if knows_the_list:
        for owner_id in owners:
            leave_out_of_recaps(restored, owner_id, hidden_summaries(restored, owner_id))
        catch_up(restored)


def _put(conn: Connection, table: str, rows: list[dict[str, Any]]) -> None:
    """Writes the live database's rows into a restored one, in place of older versions of them."""
    if not rows:
        return
    known = _columns(conn, table)
    names = [name for name in rows[0] if name in known]
    columns = sql.SQL(", ").join(map(sql.Identifier, names))
    key = {"deletion": "owner_id, id", "removed_person": "owner_id, person_id"}[table]
    conn.cursor().executemany(
        sql.SQL("INSERT INTO {} ({}) VALUES ({}) ON CONFLICT ({}) DO UPDATE SET {}").format(
            sql.Identifier(table),
            columns,
            sql.SQL(", ").join(map(sql.Placeholder, names)),
            sql.SQL(key),
            sql.SQL(", ").join(sql.SQL("{0} = excluded.{0}").format(sql.Identifier(name)) for name in names),
        ),
        rows,
    )


def staying(live: Connection, restored: Connection) -> sql.Composable:
    """Which of the live database's pages may go into a restored one, as a condition for a query on `page`."""
    if not _has(live, "deletion"):
        return sql.SQL("true")
    return sql.SQL("""
        NOT EXISTS (
            SELECT FROM deletion WHERE deletion.owner_id = page.owner_id
                AND deletion.pendant_id = page.pendant_id
                AND deletion.storage_instance = page.storage_instance
                AND page_index BETWEEN first_page AND last_page
                AND undone_at IS NULL AND (erase_after <= now() OR NOT {}))
        """).format(sql.Literal(_knows_the_list(restored)))


def undoing_ends(conn: Connection, before: datetime) -> int:
    """How many deletions could be undone, but not after going back to how the database was at some time:
    the version that ran it then had no list, so it gets a database without those recordings."""
    return conn.execute(
        """
        SELECT count(*) AS found FROM deletion
        WHERE undone_at IS NULL AND scope = 'all' AND erase_after > now()
            AND EXISTS (SELECT FROM schema_migration WHERE number = %s AND applied_at > %s)
        """,
        [_MIGRATION, before],
    ).fetchone()["found"]


def _knows_the_list(conn: Connection) -> bool:
    # The tables alone say nothing: going back leaves them with a version that does not use them.
    return _MIGRATION in applied(conn)


def _has(conn: Connection, table: str, column: str | None = None) -> bool:
    columns = _columns(conn, table)
    return column in columns if column else bool(columns)


def _columns(conn: Connection, table: str) -> set[str]:
    rows = conn.execute(
        """
        SELECT column_name AS name FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = %s
        """,
        [table],
    )
    return {row["name"] for row in rows}
