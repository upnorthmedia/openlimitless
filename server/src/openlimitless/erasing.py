"""Removes what was deleted once it can no longer be undone, and keeps it from coming back.

What is made from pages is written by derive_recordings and by whoever asks for a missing audio file. The
first holds a lock from reading the pages until its recordings are saved, and erasing waits for that lock
and then has it alone. So nothing made from pages that are being erased is written after them.

A backup still holds what was deleted since it was made. carry_over() applies the live database's list to
it before anyone can connect.
"""

from collections.abc import Collection, Iterator
from contextlib import contextmanager
from typing import Any

from psycopg import sql

from openlimitless.backup_order import ORDER_KEY
from openlimitless.db import Connection
from openlimitless.deletions import (
    NEXT_CHANGE,
    OVER,
    OVERLAPS,
    SAME_SOURCE,
    TIME_LEFT,
    bring_back,
    end_time_to_undo,
    leave_out_of_recaps,
    next_with,
    queue_erasing,
)
from openlimitless.derive_queue import queue_derive
from openlimitless.migrate import applied, migrations
from openlimitless.queue import enqueue
from openlimitless.recordings.audio_storage import every_storage, others
from openlimitless.recordings.grouping import group
from openlimitless.recordings.saving import save, take_names, transcribe
from openlimitless.recordings.shown import SHOWN_RECORDING
from openlimitless.recordings.store import Source, audio_path, find_recording, source_of

# Any number works, as long as nothing else takes locks under it.
_LOCK = 0x4F4C4552
_MIGRATION = 12
_NOT_FOR_OLDER = "\n-- An older version gets only what is above."
"""The line in it that says how much of it a database can get and still be an older version's."""
_RECORDINGS_TO_LEARN_FROM = 5
_CORRECTED = "page_index <= %(last_page)s AND last_page >= %(first_page)s"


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


def erase_rows(
    conn: Connection, source: Source, first_page: int, last_page: int, *, backup_order: str = ORDER_KEY
) -> int:
    """Removes these pages, in every copy, and all that was made from them. Returns how many rows went.

    A recording that reaches past them goes too, and what it has left becomes a recording of its own. The
    caller has the owner locked, or a database that nobody else uses.
    """
    pages = vars(source) | {"scope": "all", "first_page": first_page, "last_page": last_page}
    end_time_to_undo(conn, pages)
    _keep_the_rest(conn, source, pages)
    # Transcripts and what was made from them go with their recording. It comes first, because that is
    # the order in which other jobs take these rows.
    gone = conn.execute(f"DELETE FROM recording WHERE {SAME_SOURCE} AND {OVERLAPS}", pages).rowcount
    gone += conn.execute(
        f"DELETE FROM page WHERE {SAME_SOURCE} AND page_index BETWEEN %(first_page)s AND %(last_page)s", pages
    ).rowcount
    # What a job said when it failed can quote what it worked on. That includes a recording that these pages
    # were once part of, and that regrouping has replaced since.
    conn.execute(
        """
        DELETE FROM job WHERE owner_id = %(owner_id)s AND (
            payload ? 'recording_id' AND NOT EXISTS (
                SELECT FROM recording
                WHERE recording.owner_id = job.owner_id AND recording.id::text = payload->>'recording_id')
            OR payload ? 'transcript_id' AND NOT EXISTS (
                SELECT FROM transcript
                WHERE transcript.owner_id = job.owner_id AND transcript.id::text = payload->>'transcript_id'))
        """,
        pages,
    )
    _forget_corrections(conn, pages)
    leave_out_of_recaps(conn, source.owner_id)
    _learn_voices_again(conn, pages)
    # What is left has no audio file yet, and pages can have come that nobody has looked into.
    queue_derive(conn, **vars(source))
    _note_last_backup(conn, pages, backup_order)
    return gone


def _forget_corrections(conn: Connection, pages: dict[str, Any]) -> None:
    """Removes what was corrected in these pages, and what is quoted from them around other corrections.

    After the recordings: whoever corrects something in one holds it until that is saved.
    """
    # A restored database can be an older version's, which has none.
    if not _columns(conn, "correction"):
        return
    conn.execute(
        f"""
        DELETE FROM correction
        WHERE {SAME_SOURCE} AND {_CORRECTED}
        """,
        pages,
    )
    # People can talk at once, and then the word before can be on a later page than what follows it.
    for side in ("before", "after"):
        conn.execute(
            f"""
            UPDATE correction SET heard_{side} = '', {side}_page = NULL
            WHERE {SAME_SOURCE} AND least({side}_page, page_index) <= %(last_page)s
                AND greatest({side}_page, last_page) >= %(first_page)s AND {side}_page IS NOT NULL
            """,
            pages,
        )


def _note_last_backup(conn: Connection, pages: dict[str, Any], backup_order: str) -> None:
    """Notes which backups can have these pages: none that begins once the caller's transaction is committed.

    Erasing can be done again for days before the audio is gone, with backups made meanwhile. So the first
    time stands.
    """
    # From here to that commit no backup begins. One that had begun has its copy of the database already, and
    # one that is only in the history yet gets a later order key. backup._beginning sees to both.
    conn.execute("LOCK TABLE backup_run IN SHARE MODE")
    conn.execute(
        f"""
        UPDATE deletion SET last_backup = (SELECT coalesce(max({backup_order}), 'epoch') FROM backup_run)
        WHERE {next_with("last_backup")}
        """,
        pages,
    )


def _keep_the_rest(conn: Connection, source: Source, pages: dict[str, Any]) -> None:
    """Makes a recording of each part that is left of those with these pages, if none has it yet.

    derive_recordings does that when a deletion is asked for. But it can be waiting still or have failed for
    good, and a backup can be older than the deletion. What people said about who speaks goes with the
    recording, so it has to be on what is left before then.
    """
    rows = conn.execute(
        f"""
        SELECT *, recording.id::text FROM recording WHERE {SAME_SOURCE} AND {OVERLAPS}
        -- The shortest is the latest: of one that lost pages twice, the first is still there too.
        ORDER BY last_page - first_page
        """,
        pages,
    ).fetchall()
    for row in rows:
        found = find_recording(conn, row)
        # Its pages have changed since, so nobody can say which audio its names are for.
        if not found:
            continue
        for left in group(found[1].pages, [(pages["first_page"], pages["last_page"])]):
            there = conn.execute(
                f"""
                SELECT FROM recording WHERE {SAME_SOURCE} AND NOT ({OVERLAPS})
                    AND first_page <= %(from)s AND last_page >= %(to)s
                """,
                pages | {"from": left.first_page, "to": left.last_page},
            )
            if there.rowcount:
                continue
            name = audio_path(source, left.first_page, left.content_sha256) if left.duration_ms else None
            id = save(conn, source, left, name)
            take_names(conn, source, id, left, row["id"], found[1])
            transcribe(conn, source, id, left)


def _learn_voices_again(conn: Connection, pages: dict[str, Any]) -> None:
    """Has every voice that was learned from these pages, or may have been, made again from others.

    It is a sum of what was heard, so what came from one recording cannot be taken out of it.
    """
    owner_id = pages["owner_id"]
    from_them = """
        voice_from IS NULL OR EXISTS (
            SELECT FROM jsonb_to_recordset(voice_from) AS heard (
                pendant_id text, storage_instance text, first_page bigint, last_page bigint)
            WHERE heard.pendant_id = %(pendant_id)s AND heard.storage_instance = %(storage_instance)s
                AND heard.first_page <= %(last_page)s AND heard.last_page >= %(first_page)s)
    """
    forgotten = conn.execute(
        f"""
        UPDATE person SET voice = NULL, voice_model = NULL, voice_from = NULL
        WHERE owner_id = %(owner_id)s AND name IS NOT NULL AND voice IS NOT NULL AND ({from_them})
        RETURNING id
        """,
        pages,
    ).fetchall()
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
        [owner_id, [row["id"] for row in forgotten], _RECORDINGS_TO_LEARN_FROM],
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
        if others(storage.everything(source.folder), keep):
            raise RuntimeError("Some of the audio that was deleted is still there")


def note_erased(conn: Connection, source: Source, first_page: int, last_page: int) -> None:
    """Records that nothing of these pages is left, after looking. Raises if something is."""
    pages = vars(source) | {"scope": "all", "first_page": first_page, "last_page": last_page}
    left = conn.execute(
        f"""
        SELECT EXISTS (SELECT FROM recording WHERE {SAME_SOURCE} AND {OVERLAPS}) OR EXISTS (
            SELECT FROM page WHERE {SAME_SOURCE} AND page_index BETWEEN %(first_page)s AND %(last_page)s
        ) OR EXISTS (SELECT FROM correction WHERE {SAME_SOURCE} AND {_CORRECTED}) AS found
        """,
        pages,
    ).fetchone()
    if left["found"]:
        raise RuntimeError("Some of what was deleted is still there")
    done = conn.execute(f"SELECT id FROM deletion WHERE {next_with('erased_at')}", pages).fetchall()
    for row in done:
        conn.execute(
            f"""
            UPDATE deletion SET erased_at = now(), change = {NEXT_CHANGE}
            WHERE owner_id = %(owner_id)s AND id = %(id)s
            """,
            {"owner_id": source.owner_id, "id": row["id"]},
        )


def catch_up(conn: Connection) -> None:
    """Queues the erasing of all that is waiting for it."""
    rows = conn.execute(
        f"""
        SELECT owner_id::text, id, {TIME_LEFT} AS wait FROM deletion
        WHERE undone_at IS NULL AND erased_at IS NULL AND scope = 'all'
        """
    ).fetchall()
    for row in rows:
        queue_erasing(conn, **row)


def carry_over(restored: Connection, live: Connection) -> None:
    """Applies to a restored database what was deleted, and who was removed, since its backup was made.

    What can still be undone stays in it, hidden. A version from before the list could not hide it, and
    upgrade.go_back gives it no database while anything is on the list. It can still be given who was
    removed, and keeps that for the next update.
    """
    if not _columns(live, "deletion"):
        return
    listed = live.execute("SELECT * FROM deletion ORDER BY owner_id, change").fetchall()
    removed = live.execute("SELECT * FROM removed_person").fetchall()
    if not listed and not removed:
        return
    if not (known := knows_the_list(restored)):
        restored.execute(migrations()[_MIGRATION].partition(_NOT_FOR_OLDER)[0])
    # On a new computer the live database has an owner of its own, whose list says nothing about these.
    owners = {row["id"] for row in restored.execute("SELECT id FROM owner")}
    devices = {row["id"] for row in restored.execute("SELECT id FROM device")}
    listed = [
        row | {"asked_by": row["asked_by"] if row["asked_by"] in devices else None}
        for row in listed
        if row["owner_id"] in owners
    ]
    removed = [row for row in removed if row["owner_id"] in owners]
    already = restored.execute("SELECT * FROM removed_person").fetchall()
    removed_since = {row["owner_id"] for row in removed if row not in already}
    hidden = {
        (row["owner_id"], row["id"])
        for row in restored.execute("SELECT owner_id, id FROM deletion WHERE undone_at IS NULL")
    }
    _put(restored, "deletion", listed)
    _put(restored, "removed_person", removed)
    if _columns(restored, "person"):
        # Someone can be in the backup without a name, or only in what was heard in a part of a recording:
        # they can have been named and removed after it. Nothing there says whose voice it is, so all go.
        restored.execute(
            """
            DELETE FROM person USING removed_person
            WHERE person.owner_id = removed_person.owner_id AND (person.id = person_id
                OR name IS NULL AND person.owner_id = ANY(%s))
            """,
            [list(removed_since)],
        )
        if _columns(restored, "labeled_part"):
            restored.execute("DELETE FROM labeled_part WHERE owner_id = ANY(%s)", [list(removed_since)])
    gone = restored.execute(
        f"SELECT * FROM deletion WHERE undone_at IS NULL AND scope = 'all' AND {OVER}"
    ).fetchall()
    # A go-back can write into the old schema. New cutoffs there use its wall-clock order. Previously
    # recorded cutoffs are conservative there: the order key was never less than the recorded start.
    backup_order = ORDER_KEY if "ordered_at" in _columns(restored, "backup_run") else "started_at"
    for row in gone:
        erase_rows(restored, source_of(row), row["first_page"], row["last_page"], backup_order=backup_order)
    if known:
        for row in listed:
            if row["undone_at"] and (row["owner_id"], row["id"]) in hidden:
                # Jobs that found it hidden are done, and what undoing queued is in the live database.
                bring_back(restored, row)
        for owner_id in {row["owner_id"] for row in listed}:
            leave_out_of_recaps(restored, owner_id)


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


def keeps_from_going_back(conn: Connection, had: Collection[int]) -> str | None:
    """Why a database that had had these migrations cannot get this one's recordings, or None if it can.

    A version from before the list would show what waits to be erased, take what is erased from any phone
    that still has it, and put both in its backups.
    """
    if _MIGRATION in had:
        return None
    listed = conn.execute(
        f"""
        SELECT count(*) FILTER (WHERE NOT {OVER}) AS waiting, count(*) FILTER (WHERE {OVER}) AS gone
        FROM deletion WHERE undone_at IS NULL
        """
    ).fetchone()
    if not listed["waiting"] and not listed["gone"]:
        return None
    way_out = (
        "The time to undo that is over for some, so the server has to stay on a version that knows them."
        if listed["gone"]
        else "Undo that for every one of them first, or stay on a version that knows them."
    )
    return (
        "Recordings were deleted since the last upgrade, and the version before it does not know which "
        f"({listed['waiting'] + listed['gone']:,}). It would bring them back. {way_out}"
    )


def knows_the_list(conn: Connection) -> bool:
    # The tables alone say nothing: going back leaves them with a version that does not use them.
    return _MIGRATION in applied(conn)


def _columns(conn: Connection, table: str) -> set[str]:
    """Empty for a table that is not there. A restored database can be an older version's."""
    rows = conn.execute(
        """
        SELECT column_name AS name FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = %s
        """,
        [table],
    )
    return {row["name"] for row in rows}
