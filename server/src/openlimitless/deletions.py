"""The list of what someone deleted, and what happens the moment something is put on it or taken off.

From the commit that puts pages on the list, their recording is hidden (recordings/shown.py), and they are
neither asked of a phone nor taken from one. Their rows stay until the time to undo it is over, and then
erasing.py removes them. The entry itself stays, because a phone that was away may still bring the pages.

Every change locks the owner first. An upload holds that lock too, shared, from reading the list until its
pages are saved, so no page slips in beside the deletion that names it.
"""

from collections.abc import Sequence
from datetime import timedelta
from typing import Any
from uuid import UUID

from openlimitless import llm, people
from openlimitless.db import Connection
from openlimitless.derive_queue import queue_derive
from openlimitless.queue import enqueue
from openlimitless.recordings.corrections import put_back_again
from openlimitless.recordings.saving import take_names
from openlimitless.recordings.shown import SHOWN_RECORDING
from openlimitless.recordings.store import Source, find_recording, source_of
from openlimitless.summaries.store import TOLD, queue_recaps, queue_summary, time_zone, try_summary

TIME_TO_UNDO = timedelta(days=30)
ERASE = "erase_deleted"

SAME_SOURCE = """
    owner_id = %(owner_id)s AND pendant_id = %(pendant_id)s AND storage_instance = %(storage_instance)s
"""
OVERLAPS = "first_page <= %(last_page)s AND last_page >= %(first_page)s"
# Ranges of numeric, because one of bigint cannot end with the highest page number there is.
_PAGES = "numrange(first_page, last_page::numeric + 1)"
_THESE = "numrange(%(first_page)s, %(last_page)s::numeric + 1)"
NEXT_CHANGE = "(SELECT 1 + coalesce(max(change), 0) FROM deletion WHERE owner_id = %(owner_id)s)"
# What is left of the time to undo a deletion. The clock counts only until the end of it was noted, because
# it can be set back later, when the pages may be gone already.
TIME_LEFT = """
    CASE WHEN erasing_since IS NULL THEN greatest(erase_after - clock_timestamp(), interval '0')
        ELSE interval '0' END
"""
OVER = f"({TIME_LEFT} = interval '0')"


class Refused(Exception):
    """What was asked cannot be done to this deletion. The words are for the person who asked."""


def _with(column: str) -> str:
    """All pages of the deletions that have this, together."""
    return f"""(
        SELECT coalesce(range_agg({_PAGES}), '{{}}') FROM deletion
        WHERE {SAME_SOURCE} AND undone_at IS NULL AND scope = %(scope)s AND {column} IS NOT NULL)
    """


def next_with(column: str) -> str:
    """Picks the deletions that get this once these pages do, because others have it for all the rest of them.

    Phones can have deleted the same recording in any parts, so no single one needs to have all its pages.
    """
    return f"""
        {SAME_SOURCE} AND undone_at IS NULL AND scope = %(scope)s AND {column} IS NULL
        AND {_PAGES} <@ ({_with(column)} + nummultirange({_THESE}))
    """


def hold(conn: Connection, owner_id: str) -> None:
    """Keeps the list as it is until the caller's transaction ends. Others can hold it too."""
    conn.execute("SELECT FROM owner WHERE id = %s FOR SHARE", [owner_id])


def deleted_among(conn: Connection, owner_id: str, pages: Sequence[tuple[str, str, int]]) -> set[int]:
    """The positions of those of the pages, each a pendant, a storage and an index, that are on the list."""
    rows = conn.execute(
        """
        SELECT position - 1 AS position
        FROM unnest(%s::numeric[], %s::numeric[], %s::bigint[])
            WITH ORDINALITY AS asked (pendant_id, storage_instance, page_index, position)
        WHERE EXISTS (
            SELECT FROM deletion WHERE owner_id = %s AND undone_at IS NULL
                AND deletion.pendant_id = asked.pendant_id
                AND deletion.storage_instance = asked.storage_instance
                AND page_index BETWEEN first_page AND last_page)
        """,
        [*([page[column] for page in pages] for column in range(3)), owner_id],
    )
    return {row["position"] for row in rows}


def deleted_ranges(conn: Connection, source: Source) -> list[tuple[int, int]]:
    """The first and last page of everything deleted from a source."""
    rows = conn.execute(
        f"""
        SELECT first_page, last_page FROM deletion
        WHERE {SAME_SOURCE} AND undone_at IS NULL AND scope = 'all'
        """,
        vars(source),
    )
    return [(row["first_page"], row["last_page"]) for row in rows]


def find(conn: Connection, owner_id: str, id: UUID | str) -> dict[str, Any] | None:
    return conn.execute("SELECT * FROM deletion WHERE owner_id = %s AND id = %s", [owner_id, id]).fetchone()


def ask(
    conn: Connection,
    source: Source,
    id: UUID,
    first_page: int,
    last_page: int,
    device_id: str,
    time: timedelta = TIME_TO_UNDO,
) -> dict[str, Any]:
    """Puts pages on the list and hides their recording. Asked again with the same id, it changes nothing.

    The time to undo it can have begun on the device, days before it reached the server.
    """
    people.lock(conn, source.owner_id)
    note_what_is_over(conn, source.owner_id)
    pages = {"first_page": first_page, "last_page": last_page}
    if known := find(conn, source.owner_id, id):
        if source_of(known) != source or any(known[name] != page for name, page in pages.items()):
            raise Refused("This id belongs to a deletion of other pages. Make a new one.")
        return known
    row = conn.execute(
        f"""
        INSERT INTO deletion (owner_id, id, pendant_id, storage_instance, first_page, last_page, asked_by,
            erase_after, erasing_since, erased_at, last_backup, change)
        SELECT %(owner_id)s, %(id)s, %(pendant_id)s, %(storage_instance)s, %(first_page)s, %(last_page)s,
            %(device_id)s, now() + CASE WHEN erasing_since IS NULL THEN %(time)s ELSE interval '0' END,
            erasing_since, erased_at, last_backup, {NEXT_CHANGE}
        -- Other phones can have deleted all these pages long ago, together. Then this one cannot be undone
        -- either, and no backup has it from after the last of them went. So each of the three is from when
        -- those that had it by then first had all these pages, or null.
        FROM (
            SELECT min(erasing_since) FILTER (WHERE {_THESE} <@ ended) AS erasing_since,
                min(erased_at) FILTER (WHERE {_THESE} <@ erased) AS erased_at,
                min(last_backup) FILTER (WHERE {_THESE} <@ gone) AS last_backup
            FROM (
                SELECT *, range_agg({_PAGES}) OVER (ORDER BY erasing_since) AS ended,
                    range_agg({_PAGES}) OVER (ORDER BY erased_at) AS erased,
                    range_agg({_PAGES}) OVER (ORDER BY last_backup) AS gone
                FROM deletion
                WHERE {SAME_SOURCE} AND undone_at IS NULL AND scope = 'all' AND {OVERLAPS}
            ) AS others
        ) AS those
        RETURNING *
        """,
        vars(source) | pages | {"id": id, "device_id": device_id, "time": time},
    ).fetchone()
    if not row["erased_at"]:
        leave_out_of_recaps(conn, source.owner_id)
        queue_derive(conn, **vars(source))
        queue_erasing(conn, source.owner_id, row["id"], row["erase_after"] - row["asked_at"])
    return row


def undo(conn: Connection, owner_id: str, id: UUID) -> dict[str, Any] | None:
    """Takes a deletion off the list, and everything is as it was. None if there is no such deletion.

    What another deletion has erased of it, or is erasing, stays deleted.
    """
    people.lock(conn, owner_id)
    note_what_is_over(conn, owner_id)
    row = find(conn, owner_id, id)
    if not row or row["undone_at"]:
        return row
    if row["erasing_since"]:
        # The refusal rolls back, and what someone has been told has to stay so.
        conn.commit()
        raise Refused("The time to undo this is over.")
    # Two phones can each have deleted the same recording. With one of the two left, it stays hidden. One that
    # shares only pages with it that stay deleted anyway hides nothing of it, and is left alone.
    waiting = conn.execute(
        f"""
        SELECT id, first_page, last_page FROM deletion
        WHERE {SAME_SOURCE} AND undone_at IS NULL AND erasing_since IS NULL AND scope = %(scope)s
            AND NOT ({_PAGES} * {_THESE}) <@ {_with("erasing_since")}
        """,
        row,
    ).fetchall()
    for other in waiting:
        conn.execute(
            f"""
            UPDATE deletion SET undone_at = now(), change = {NEXT_CHANGE}
            WHERE owner_id = %(owner_id)s AND id = %(id)s
            """,
            {"owner_id": owner_id, "id": other["id"]},
        )
    pages = {
        "first_page": min(other["first_page"] for other in waiting),
        "last_page": max(other["last_page"] for other in waiting),
    }
    bring_back(conn, row | pages)
    return find(conn, owner_id, id)


def erase_now(conn: Connection, owner_id: str, id: UUID) -> dict[str, Any] | None:
    """Ends the time to undo a deletion. None if there is no such deletion."""
    people.lock(conn, owner_id)
    row = find(conn, owner_id, id)
    if not row or row["erased_at"]:
        return row
    if row["undone_at"]:
        raise Refused("This deletion was undone.")
    end_time_to_undo(conn, row)
    queue_erasing(conn, owner_id, id)
    return find(conn, owner_id, id)


def changed_since(conn: Connection, owner_id: str, change: int, most: int) -> list[dict[str, Any]]:
    note_what_is_over(conn, owner_id)
    return conn.execute(
        "SELECT * FROM deletion WHERE owner_id = %s AND change > %s ORDER BY change LIMIT %s",
        [owner_id, change, most],
    ).fetchall()


def note_what_is_over(conn: Connection, owner_id: str) -> None:
    """Ends the time to undo every deletion for which it has run out.

    Nothing writes to the row at that moment, and erasing can take days when a bucket is away. A phone that
    asks for what is new would go on offering to undo it.
    """
    over = f"""
        SELECT * FROM deletion
        WHERE owner_id = %s AND undone_at IS NULL AND erasing_since IS NULL AND {OVER}
        """
    if not conn.execute(over, [owner_id]).fetchall():
        return
    people.lock(conn, owner_id)
    for row in conn.execute(over, [owner_id]).fetchall():
        end_time_to_undo(conn, row)


def end_time_to_undo(conn: Connection, pages: dict[str, Any]) -> None:
    """Notes that these pages cannot be brought back any more, nor a deletion that has no others left.

    Nothing takes that back. It has to be committed before any of the pages is gone, or together with that.
    The caller has the owner locked.
    """
    over = conn.execute(f"SELECT id FROM deletion WHERE {next_with('erasing_since')}", pages).fetchall()
    for row in over:
        conn.execute(
            f"""
            UPDATE deletion SET erasing_since = now(), erase_after = least(erase_after, now()),
                change = {NEXT_CHANGE}
            WHERE owner_id = %(owner_id)s AND id = %(id)s
            """,
            pages | row,
        )


def queue_erasing(conn: Connection, owner_id: str, id: UUID | str, wait: timedelta = timedelta()) -> None:
    enqueue(conn, owner_id, ERASE, {"deletion_id": str(id)}, dedup_key=str(id), delay=wait)


def leave_out_of_recaps(conn: Connection, owner_id: str) -> None:
    """Drops the recaps that say something of a deleted recording, and has their days written again.

    A summary that was written again has another id, and nothing says any more whose the old one was. So a
    recap goes when any summary it was made from is not there to be seen.
    """
    conn.execute(
        f"""
        DELETE FROM recap WHERE owner_id = %(owner_id)s
            AND NOT summary_ids <@ ARRAY(SELECT id FROM ({TOLD}) AS told)
        """,
        {"owner_id": owner_id, "zone": time_zone(conn)},
    )
    # What the model said when it failed can quote a recording, and the job names only a day. One that is
    # at work now can still fail over what it has read, and without its row it has nowhere to say so.
    conn.execute(
        "DELETE FROM job WHERE owner_id = %s AND kind = 'recap' AND status <> 'done'",
        [owner_id],
    )
    queue_recaps(conn, owner_id)


def bring_back(conn: Connection, row: dict[str, Any]) -> None:
    """Has what was just taken off the list go on from where it was. The caller has the owner locked."""
    source = source_of(row)
    queue_derive(conn, **vars(source))
    _join(conn, source)
    # Nothing was transcribed or summarized while it was hidden, and jobs that found it hidden are done.
    found = conn.execute(
        f"""
        SELECT recording.id::text AS recording_id, transcript.id::text AS transcript_id,
            transcript.status, again, summary.status AS summary
        FROM recording JOIN transcript ON transcript.owner_id = recording.owner_id
            AND recording_id = recording.id
        LEFT JOIN summary ON summary.owner_id = transcript.owner_id AND transcript_id = transcript.id
        WHERE recording.owner_id = %(owner_id)s AND pendant_id = %(pendant_id)s
            AND storage_instance = %(storage_instance)s AND {OVERLAPS}
        """,
        row,
    ).fetchall()
    for one in found:
        for kind, state in (("transcribe", one["status"]), ("transcribe_again", one["again"])):
            if state in ("queued", "running"):
                enqueue(
                    conn, source.owner_id, kind, {"recording_id": one["recording_id"]}, one["recording_id"]
                )
        if one["status"] == "ready" and one["summary"] in ("queued", "running"):
            try_summary(conn, source.owner_id, one["transcript_id"])
        elif one["status"] == "ready" and not one["summary"] and llm.is_on():
            queue_summary(conn, source.owner_id, one["transcript_id"])
    queue_recaps(conn, source.owner_id)


def _join(conn: Connection, source: Source) -> None:
    """Removes what was left of recordings while a part of them was deleted. They have those pages again."""
    rows = conn.execute(
        f"""
        SELECT * FROM {SHOWN_RECORDING} WHERE {SAME_SOURCE} ORDER BY first_page, last_page DESC, id
        """,
        vars(source),
    ).fetchall()
    whole: dict[str, Any] = {"last_page": -1}
    longer = {}
    for row in rows:
        if row["last_page"] > whole["last_page"]:
            whole = row
            continue
        # Someone can have named a voice in it meanwhile.
        joined, part = find_recording(conn, whole), find_recording(conn, row)
        if joined and part and take_names(conn, source, whole["id"], joined[1], row["id"], part[1]):
            people.label_again(conn, source.owner_id, whole["id"])
        conn.execute("DELETE FROM recording WHERE owner_id = %s AND id = %s", [source.owner_id, row["id"]])
        longer[whole["id"]] = None
    for id in longer:
        # Someone can have corrected a word in it too, or taken a correction back.
        put_back_again(conn, source.owner_id, id)
