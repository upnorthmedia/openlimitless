"""Where the audio made from pages is kept: the data folder, or a bucket in an S3-compatible store.

OPENLIMITLESS_AUDIO_STORAGE picks one, and docs/scaling.md lists the settings. A file's name
is the same in both and is what the recording table keeps. Any missing file is made again from the
pages, so changing from one to the other copies nothing.
"""

import hashlib
import os
import re
import tempfile
import time
from collections.abc import Container, Iterable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from functools import cache
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from starlette.background import BackgroundTask
from starlette.responses import FileResponse, Response, StreamingResponse

from openlimitless.settings import settings

_MEDIA_TYPE = "audio/ogg"
_CHUNK = 64 * 1024
_ENDING = ".opus"


class Unavailable(Exception):
    """The bucket cannot be reached, or it or the disk refuses the server. The message holds no key."""


class AudioStorage(Protocol):
    def exists(self, name: str) -> bool: ...

    def files(self, folder: str) -> dict[str, float]:
        """The names of the files in a folder, each with when it was written, in Unix seconds."""
        ...

    def size(self, folder: str) -> int:
        """The bytes of every file in a folder and the folders inside it.

        Raises Unavailable rather than count only a part. Call size_in_time when somebody waits for it.
        """
        ...

    def everything(self, folder: str) -> set[str]:
        """The names of the files in a folder, and of those that a bucket keeps old versions of.

        Raises Unavailable when the bucket does not say, because then some could be left.
        """
        ...

    def write(self, name: str, data: bytes) -> None:
        """The whole file or none of it, so nobody is ever sent half of one."""
        ...

    def delete(self, name: str) -> None: ...

    def read(self, name: str, start: int = 0, end: int | None = None) -> Iterator[bytes]:
        """The bytes of a file that is there, from start up to end."""
        ...

    def erase(self, folder: str, keep: Container[str]) -> None:
        """Removes every file in a folder but those to keep, with what stopped writes left there and the
        old versions a bucket keeps of deleted files. Raises Unavailable as everything() does."""
        ...

    def response(self, name: str, asked: Mapping[str, str]) -> Response | None:
        """Sends the file, or the range of it the request's headers ask for. None if there is none."""
        ...


def audio_storage() -> AudioStorage:
    """The storage the environment chooses. Raises ValueError if its settings are not complete."""
    kind = os.environ.get("OPENLIMITLESS_AUDIO_STORAGE") or "local"
    if kind == "local":
        return LocalStorage(settings().data_dir)
    if kind != "s3":
        raise ValueError(f"OPENLIMITLESS_AUDIO_STORAGE can be local or s3, not {kind!r}")
    return _bucket()


def others(names: Iterable[str], keep: Container[str]) -> list[str]:
    """The files that are not to be kept, nor being written to become one that is."""
    return [name for name in names if "".join(name.partition(_ENDING)[:2]) not in keep]


def every_storage() -> list[AudioStorage]:
    """The storage in use, and the other one if this server can reach it.

    Changing from one to the other leaves the old files where they were.
    """
    storages: list[AudioStorage] = [LocalStorage(settings().data_dir)]
    if all(_bucket_settings().values()):
        storages.append(_bucket())
    return storages


def _bucket_settings() -> dict[str, str | None]:
    needed = ("BUCKET", "ACCESS_KEY_ID", "SECRET_ACCESS_KEY")
    return {f"OPENLIMITLESS_S3_{name}": os.environ.get(f"OPENLIMITLESS_S3_{name}") for name in needed}


def _bucket() -> "S3Storage":
    # Keys are taken from these and nowhere else. Left to itself, boto3 would also look in
    # files in the home folder and ask the machine it runs on.
    values = _bucket_settings()
    if missing := [name for name, value in values.items() if not value]:
        raise ValueError(f"OPENLIMITLESS_AUDIO_STORAGE is s3, which also needs {', '.join(missing)}")
    return _s3_storage(
        *values.values(),
        os.environ.get("OPENLIMITLESS_S3_ENDPOINT") or None,
        os.environ.get("OPENLIMITLESS_S3_REGION") or "us-east-1",
    )


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self._root = root

    def exists(self, name: str) -> bool:
        return (self._root / name).exists()

    def files(self, folder: str) -> dict[str, float]:
        path = self._root / folder
        found: dict[str, float] = {}
        for file in path.iterdir() if path.exists() else ():
            # A file another process is writing gets its final name while this looks.
            with suppress(FileNotFoundError):
                found[f"{folder}/{file.name}"] = file.stat().st_mtime
        return found

    def size(self, folder: str) -> int:
        def refuse(error: OSError) -> None:
            # Without a recording there is no folder, and a file can go while this looks. os.walk would
            # pass over everything else too.
            if not isinstance(error, FileNotFoundError):
                raise Unavailable(f"Cannot read the audio folder: {error}") from None

        found = 0
        for path, _, names in os.walk(self._root / folder, onerror=refuse):
            for name in names:
                try:
                    found += os.stat(os.path.join(path, name)).st_size
                except OSError as error:
                    refuse(error)
        return found

    def everything(self, folder: str) -> set[str]:
        return set(self.files(folder))

    def write(self, name: str, data: bytes) -> None:
        target = self._root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        # If this stops half way, the name still says which recording the piece belongs to.
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=f"{target.name}.", delete=False) as file:
            file.write(data)
            file.flush()
            # Without this a power cut can leave an empty file under the final name.
            os.fsync(file.fileno())
        os.replace(file.name, target)

    def delete(self, name: str) -> None:
        (self._root / name).unlink(missing_ok=True)

    def read(self, name: str, start: int = 0, end: int | None = None) -> Iterator[bytes]:
        with (self._root / name).open("rb") as file:
            file.seek(start)
            left = (os.fstat(file.fileno()).st_size if end is None else end) - start
            while left > 0 and (chunk := file.read(min(left, _CHUNK))):
                left -= len(chunk)
                yield chunk

    def erase(self, folder: str, keep: Container[str]) -> None:
        for name in others(self.files(folder), keep):
            self.delete(name)

    def response(self, name: str, asked: Mapping[str, str]) -> Response | None:
        # FileResponse reads the range from the request itself.
        return FileResponse(self._root / name, media_type=_MEDIA_TYPE) if self.exists(name) else None


# A store sends one range at a time. A request for several is answered with the whole file,
# which HTTP allows.
_ONE_RANGE = re.compile(r"bytes=(\d+-\d*|-\d+)")

# In seconds. The web app takes a server that has not answered after 15 for one that is away, and adding up
# a bucket takes a request for every 1,000 files.
_TO_ADD_UP = 6

# boto3 tries again and limits only the wait for the next piece of an answer, so a slow one can outlast the
# request that wanted it. All requests share these few threads, or each would leave one more behind.
_ASIDE = ThreadPoolExecutor(4, "audio-size")


def size_in_time(storage: AudioStorage, folder: str) -> int:
    """size, or Unavailable once _TO_ADD_UP has passed, whatever the storage is doing by then."""
    adding_up = _ASIDE.submit(storage.size, folder)
    try:
        return adding_up.result(_TO_ADD_UP)
    except TimeoutError:
        # Ends only one that still waits for a thread.
        adding_up.cancel()
        raise Unavailable(f"The audio could not be added up within {_TO_ADD_UP} seconds") from None


# Cloudflare R2. Its documentation lists both reading and changing whether a bucket keeps old versions as
# not implemented, so none of its buckets can.
_KEEPS_NO_VERSIONS = ".r2.cloudflarestorage.com"


@cache
def _s3_storage(bucket: str, key: str, secret: str, endpoint: str | None, region: str) -> "S3Storage":
    """One client for the process: making one is slow, and it can be shared between threads."""
    client = boto3.session.Session().client(
        "s3",
        endpoint_url=endpoint,
        region_name=region,
        aws_access_key_id=key,
        aws_secret_access_key=secret,
        config=Config(
            connect_timeout=5,
            read_timeout=30,
            retries={"total_max_attempts": 3, "mode": "standard"},
            # boto3 otherwise adds checksums that many S3-compatible stores refuse.
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        ),
    )
    return S3Storage(client, bucket)


class S3Storage:
    def __init__(self, client: Any, bucket: str) -> None:
        self._client = client
        self._bucket = bucket

    def exists(self, name: str) -> bool:
        return self._head(name) is not None

    def files(self, folder: str) -> dict[str, float]:
        return {
            item["Key"]: item["LastModified"].timestamp() for page in self._pages(folder) for item in page
        }

    def size(self, folder: str) -> int:
        found, until = 0, time.monotonic() + _TO_ADD_UP
        for page in self._pages(folder):
            found += sum(item["Size"] for item in page)
            # Nobody waits for the rest any more.
            if time.monotonic() > until:
                raise Unavailable(f"The bucket did not list its files within {_TO_ADD_UP} seconds")
        return found

    def _pages(self, folder: str) -> Iterator[list[dict[str, Any]]]:
        with _reaching():
            pages = self._client.get_paginator("list_objects_v2").paginate(
                Bucket=self._bucket, Prefix=f"{folder}/"
            )
            for page in pages:
                yield page.get("Contents", [])

    def everything(self, folder: str) -> set[str]:
        with _reaching():
            return {*self.files(folder), *(name for name, _ in self._versions(folder))}

    def write(self, name: str, data: bytes) -> None:
        with _reaching():
            self._client.put_object(Bucket=self._bucket, Key=name, Body=data, ContentType=_MEDIA_TYPE)

    def delete(self, name: str) -> None:
        with _reaching():
            self._client.delete_object(Bucket=self._bucket, Key=name)

    def read(self, name: str, start: int = 0, end: int | None = None) -> Iterator[bytes]:
        # Asked now and not at the first byte, so a store that is away is known before an answer starts.
        wanted = f"bytes={start}-{'' if end is None else end - 1}"
        with _reaching():
            return _chunks(self._client.get_object(Bucket=self._bucket, Key=name, Range=wanted)["Body"])

    def erase(self, folder: str, keep: Container[str]) -> None:
        for name in others(self.files(folder), keep):
            self.delete(name)
        with _reaching():
            for name, version in self._versions(folder):
                if name not in keep:
                    self._client.delete_object(Bucket=self._bucket, Key=name, VersionId=version)

    def _versions(self, folder: str) -> list[tuple[str, str]]:
        """Every version of every file in a folder, and the marks that a bucket keeps of deleted ones.

        Raises when nobody can say what there is: a key without the right to ask, a store that is away, or
        one that cannot list them and does not say either that it has none.
        """
        pages = self._client.get_paginator("list_object_versions").paginate(
            Bucket=self._bucket, Prefix=f"{folder}/"
        )
        try:
            return [
                (item["Key"], item["VersionId"])
                for page in pages
                for item in [*page.get("Versions", []), *page.get("DeleteMarkers", [])]
            ]
        except ClientError as error:
            if _has_no_such_call(error) and self._never_kept_versions():
                return []
            raise

    def _never_kept_versions(self) -> bool:
        """Whether that is certain. A bucket that no longer keeps old versions still has those it kept."""
        try:
            return "Status" not in self._client.get_bucket_versioning(Bucket=self._bucket)
        except ClientError as error:
            if not _has_no_such_call(error):
                raise
            # That says something of the store and not of the bucket: a gateway without either call can be
            # in front of one that keeps old versions.
            store = urlsplit(self._client.meta.endpoint_url)
            return store.scheme == "https" and (store.hostname or "").endswith(_KEEPS_NO_VERSIONS)

    def response(self, name: str, asked: Mapping[str, str]) -> Response | None:
        # A name changes with its content, so it serves to tell one version from another.
        etag = f'"{hashlib.sha256(name.encode()).hexdigest()[:32]}"'
        wanted = asked.get("range", "")
        partial = _ONE_RANGE.fullmatch(wanted) and asked.get("if-range", etag) == etag
        with _reaching():
            try:
                found = self._client.get_object(
                    Bucket=self._bucket, Key=name, **({"Range": wanted} if partial else {})
                )
            except ClientError as error:
                code = error.response["Error"]["Code"]
                if code == "NoSuchKey":
                    return None
                if code != "InvalidRange" or (size := self._head(name)) is None:
                    raise
                return Response(status_code=416, headers={"content-range": f"bytes */{size}"})
        headers = {"accept-ranges": "bytes", "content-length": str(found["ContentLength"]), "etag": etag}
        if "ContentRange" in found:
            headers["content-range"] = found["ContentRange"]
        body = found["Body"]
        return StreamingResponse(
            _chunks(body),
            status_code=206 if "ContentRange" in found else 200,
            headers=headers,
            media_type=_MEDIA_TYPE,
            background=BackgroundTask(body.close),
        )

    def _head(self, name: str) -> int | None:
        """The file's size, or None if there is no such file."""
        with _reaching():
            try:
                return self._client.head_object(Bucket=self._bucket, Key=name)["ContentLength"]
            except ClientError as error:
                if error.response["Error"]["Code"] == "404":
                    return None
                raise


def _has_no_such_call(error: ClientError) -> bool:
    """Whether a store says that it does not have what was asked for at all."""
    return error.response["ResponseMetadata"].get("HTTPStatusCode") == 501


def _chunks(body: Any) -> Iterator[bytes]:
    try:
        with _reaching():
            yield from body.iter_chunks(_CHUNK)
    finally:
        body.close()


@contextmanager
def _reaching() -> Iterator[None]:
    try:
        yield
    except ClientError as error:
        # Only the code: some stores put the key's id in their message.
        code = error.response["Error"]["Code"]
        raise Unavailable(f"The bucket refused {error.operation_name}: {code}") from None
    except BotoCoreError as error:
        raise Unavailable(f"Cannot reach the bucket: {error}") from None
