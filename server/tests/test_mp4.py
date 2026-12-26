"""The second format a recording's audio is offered in, because Safari seeks wrongly in the first.

From the web app's brief: "where one cannot, have the server offer a second format rather than re-encode
everything". These hold the bytes to the pendant's own. The browser tests check the length and the times that
a browser reports. Nothing here listens to the sound, and web/README.md says how that was measured.
"""

import io
from collections.abc import Callable

import av
import pytest
from fastapi.testclient import TestClient
from pendant import audio_pages, speech, store

from openlimitless.db import Connection


@pytest.fixture
def audio(api: TestClient, conn: Connection, owner: str, work: Callable[..., None]) -> str:
    """Where the recording of the simulated pendant's speech has its audio."""
    store(conn, owner, audio_pages(speech()))
    work("derive_recordings")
    [recording] = api.get("/v1/recordings").json()["recordings"]
    return f"/v1/recordings/{recording['id']}/audio"


def test_the_mp4_has_the_pendants_own_packets_each_at_its_time(api: TestClient, audio: str) -> None:
    answer = api.get(audio, params={"format": "mp4"})
    assert (answer.status_code, answer.headers["Content-Type"]) == (200, "audio/mp4")
    with av.open(io.BytesIO(answer.content), format="mp4") as file:
        [stream] = file.streams
        packets = [packet for packet in file.demux(stream) if packet.size]
        assert (stream.codec_context.name, stream.codec_context.sample_rate) == ("opus", 48_000)
        assert float(stream.duration * stream.time_base) == 11.74
        assert [bytes(packet) for packet in packets] == speech()
        starts = [float(packet.pts * packet.time_base) for packet in packets]
        assert starts == pytest.approx([number * 0.02 for number in range(587)])


def test_the_mp4_tells_a_player_to_start_80_ms_early(api: TestClient, audio: str) -> None:
    """Encapsulation of Opus in ISO Base Media File Format, 4.3.6.2: "Opus bitstream requires at least 80
    millisecond pre-roll after each random access to get correct output." Without it, the sound after a jump
    starts wrong in a player that goes by the file. FFmpeg writes the same first box for these packets."""
    whole = api.get(audio, params={"format": "mp4"}).content
    four_packets_before = b"\0\0\0\x1asgpd\1\0\0\0roll\0\0\0\2\0\0\0\1\xff\xfc"
    all_587_packets = b"\0\0\0\x1csbgp\0\0\0\0roll\0\0\0\1\0\0\2\x4b\0\0\0\1"
    assert four_packets_before + all_587_packets in whole


def test_the_mp4_can_be_read_in_parts(api: TestClient, audio: str) -> None:
    def ask(wanted: str, **headers: str) -> tuple[int, bytes, str | None]:
        answer = api.get(audio, params={"format": "mp4"}, headers={"Range": wanted, **headers})
        assert int(answer.headers["Content-Length"]) == len(answer.content)
        return answer.status_code, answer.content, answer.headers.get("Content-Range")

    answer = api.get(audio, params={"format": "mp4"})
    whole, size = answer.content, len(answer.content)
    # The header is about 3 KB, so these are inside it, across its end, and behind it.
    for first, last in ((0, 1), (1000, 9999), (20_000, 20_099)):
        assert ask(f"bytes={first}-{last}") == (
            206, whole[first : last + 1], f"bytes {first}-{last}/{size}",
        )  # fmt: skip
    assert ask("bytes=20000-") == (206, whole[20_000:], f"bytes 20000-{size - 1}/{size}")
    assert ask("bytes=-500") == (206, whole[-500:], f"bytes {size - 500}-{size - 1}/{size}")
    assert ask(f"bytes=0-{size * 2}") == (206, whole, f"bytes 0-{size - 1}/{size}")
    assert ask(f"bytes={size}-") == (416, b"", f"bytes */{size}")
    assert ask("bytes=0-1,5-6")[:2] == (200, whole)
    assert ask(f"bytes={'9' * 5000}-")[:2] == (200, whole)
    tag = answer.headers["ETag"]
    assert ask("bytes=0-1", **{"If-Range": tag})[0] == 206
    assert ask("bytes=0-1", **{"If-Range": '"an older file"'})[:2] == (200, whole)


@pytest.mark.parametrize("format", ["ogg", "mp4"])
def test_a_browser_keeps_no_audio_that_would_outlast_signing_out(
    api: TestClient, audio: str, format: str
) -> None:
    assert api.get(audio, params={"format": format}).headers["Cache-Control"] == "no-store"


def test_an_unknown_format_is_refused(api: TestClient, audio: str) -> None:
    assert api.get(audio, params={"format": "mp3"}).status_code == 422
