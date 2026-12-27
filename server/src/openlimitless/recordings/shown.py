"""Which recordings anyone may see: those that nobody deleted.

A deleted recording keeps its rows until it is erased, so that undoing brings back all of it. Whatever
reads recordings for someone, or sends their words anywhere, reads them from here and not from the table.
"""

DELETED = """
    deletion.owner_id = recording.owner_id AND deletion.pendant_id = recording.pendant_id
    AND deletion.storage_instance = recording.storage_instance
    AND deletion.undone_at IS NULL AND deletion.scope = 'all'
    AND deletion.first_page <= recording.last_page AND deletion.last_page >= recording.first_page
"""

SHOWN_RECORDING = f"""
    (SELECT * FROM recording WHERE NOT EXISTS (SELECT FROM deletion WHERE {DELETED})) AS recording
"""
"""Goes where a query would name the table, and has the table's name and columns."""

SHOWN_CORRECTION = """
    (correction.last_page <= {last_page} OR NOT EXISTS (
        SELECT FROM deletion WHERE deletion.owner_id = correction.owner_id
            AND deletion.pendant_id = correction.pendant_id
            AND deletion.storage_instance = correction.storage_instance
            AND deletion.undone_at IS NULL AND deletion.scope = 'all'
            AND deletion.first_page <= correction.last_page AND deletion.last_page > {last_page}))
"""
"""For what is left of a recording, up to this last page, when a part of it was deleted. A correction that
reaches into that part would tell what was said there."""

TITLE_ORDER = "page_index, last_page DESC, id"
"""Of several titles in a recording, it has the first in this order. So the one that was given to the whole
comes before one that was given to what was left of it for a while."""

HIDDEN_SEGMENTS = f"""
    SELECT segment.id FROM deletion JOIN recording ON {DELETED}
    JOIN transcript ON transcript.owner_id = recording.owner_id AND transcript.recording_id = recording.id
    JOIN segment ON segment.owner_id = transcript.owner_id AND segment.transcript_id = transcript.id
    WHERE deletion.owner_id = %(owner)s
"""
"""For a query that takes the best few segments before it knows their recordings: deleted ones among them
would take the places of others."""
