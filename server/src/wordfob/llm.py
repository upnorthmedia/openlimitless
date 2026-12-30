"""The language model that writes about recordings: a local one, or a hosted one with the person's own key.

Off until WORDFOB_AI_PROVIDER is set. Anything that needs a model describes its answer as a
Shape and asks for it:

    class Reply(Shape):
        answer: str = at_most(900)

    if model := load_model():
        reply = model.write("Answer from these lines only.", lines, Reply)

ModelAway is worth another try later. Any other ModelError needs someone to look at it.
"""

import http.client
import ipaddress
import json
import os
import socket
import time
from collections.abc import Callable
from typing import Any, Protocol
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError

_CONNECT_SECONDS = 10
_ANSWER_SECONDS = 15 * 60
_LOCAL_SECONDS = 300
_LOCAL_TOKENS = 600
_MOST_LOCAL_TOKENS = 2000
_LONGEST_ANSWER = 4 * 1024 * 1024
_LIMITS = ("maxLength", "maxItems")
# The only words of a service's that are passed on. What it says beside them can quote what it was sent, and
# errors are logged and kept, also when the recording they are about is deleted meanwhile.
_REASONS = {
    "billing_hard_limit_reached", "content_filter", "content_policy_violation", "context_length_exceeded",
    "insufficient_quota", "invalid_request_error", "invalid_value", "model_not_found",
    "unknown_parameter", "unsupported_parameter", "unsupported_value",
}  # fmt: skip

# What only this computer, its own network or its VPN can reach. 100.64.0.0/10 is Tailscale's.
_PRIVATE = [
    ipaddress.ip_network(network)
    for network in (
        "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "100.64.0.0/10",
        "::1/128", "fc00::/7", "fe80::/10",
    )
]  # fmt: skip


class ModelError(Exception):
    """The model gave nothing that can be used. The message is for people and never holds the key."""


class ModelAway(ModelError):
    """The model cannot be reached, or is too busy. The same request may work later."""


class Shape(BaseModel):
    """What an answer has to look like. Hosted models refuse a schema that allows other fields."""

    model_config = ConfigDict(extra="forbid")


def at_most(characters: int, description: str | None = None) -> Any:
    """A text in a Shape that a local model ends at this length, so that an answer which runs on is still
    complete. Without it the reply limit cuts such an answer off, and all of it is lost. Lengths are told to
    the model only: no answer is refused over one."""
    return Field(description=description, json_schema_extra={"maxLength": characters})


class Model(Protocol):
    provider: str
    name: str
    context_tokens: int
    """How much it reads and writes at once. Ollama drops what does not fit and says nothing."""

    def write[Answer: Shape](
        self, instructions: str, text: str, answer: type[Answer], within: float = _ANSWER_SECONDS,
        before_each: Callable[[], None] = lambda: None,
    ) -> Answer:  # fmt: skip
        """Gives up after so many seconds. One answer can take two requests, and what before_each raises
        keeps the next one from being sent."""
        ...


def is_on() -> bool:
    return bool(os.environ.get("WORDFOB_AI_PROVIDER"))


def load_model() -> Model | None:
    """The model the settings name, or None when the person has not chosen one."""
    if not is_on():
        return None
    provider = os.environ["WORDFOB_AI_PROVIDER"]
    if provider not in _PROVIDERS:
        raise ModelError(f"WORDFOB_AI_PROVIDER is {provider!r}. It has to be local or hosted.")
    return _PROVIDERS[provider]()


def who_is_sent_words() -> dict[str, str]:
    """What the server tells its devices about the model: its kind and, for a hosted one, the host name."""
    try:
        model = load_model()
    except (ModelError, ValueError):
        # Settings that cannot work send nothing. A malformed number or address raises the ValueError,
        # and must not cost a phone the answer it checks its pairing with.
        model = None
    if isinstance(model, HostedModel):
        return {"provider": model.provider, "host": model.host}
    return {"provider": model.provider if model else "none"}


def was_away(error: str) -> bool:
    """Whether a job that gave up did so because of ModelAway. Takes the error as the worker writes it."""
    return error.startswith(f"{ModelAway.__name__}: ")


class _ChatModel:
    """Speaks OpenAI's Chat Completions, which local programs and hosted services both answer."""

    provider: str
    usual_context_tokens: int

    def __init__(self, url: str) -> None:
        self.name = _setting("MODEL")
        self.context_tokens = int(os.environ.get("WORDFOB_AI_CONTEXT_TOKENS") or self.usual_context_tokens)
        if self.context_tokens < 2048:
            raise ModelError("WORDFOB_AI_CONTEXT_TOKENS has to be at least 2048.")
        self._url = urlsplit(url.rstrip("/"))
        self._host = self._url.hostname
        if not self._host or self._url.scheme not in ("http", "https"):
            raise ModelError("WORDFOB_AI_URL has to start with http:// or https:// and name a server.")

    def write[Answer: Shape](
        self, instructions: str, text: str, answer: type[Answer], within: float = _ANSWER_SECONDS,
        before_each: Callable[[], None] = lambda: None,
    ) -> Answer:  # fmt: skip
        body = {
            "model": self.name,
            "messages": [{"role": "system", "content": instructions}, {"role": "user", "content": text}],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "answer", "strict": True, "schema": self._schema(answer)},
            },
        }
        choice = self._choice(body, within, before_each)
        if choice.get("finish_reason") == "length":
            raise ModelError(
                f"{self.name} ran out of room before it finished. Give it a longer context, and put its"
                " length in WORDFOB_AI_CONTEXT_TOKENS."
            )
        try:
            content = choice["message"]["content"] or ""
            if not isinstance(content, str):
                raise TypeError
        except (LookupError, TypeError):
            raise ModelError(f"{self._host} did not answer like a language model.") from None
        try:
            # Some servers ignore the schema and put the JSON in a code block.
            return answer.model_validate_json(content[content.find("{") : content.rfind("}") + 1])
        except ValidationError:
            raise ModelError(f"{self.name} did not answer in the form it was asked for.") from None

    def _schema(self, answer: type[Shape]) -> dict[str, Any]:
        return answer.model_json_schema()

    def _choice(self, body: dict[str, Any], within: float, before_each: Callable[[], None]) -> dict[str, Any]:
        before_each()
        status, reply = self._post(json.dumps(body).encode(), within)
        if status != 200:
            raise self._refusal(status, reply)
        try:
            choice = json.loads(reply)["choices"][0]
            if isinstance(choice, dict):
                return choice
        except (ValueError, LookupError, TypeError):
            pass
        raise ModelError(f"{self._host} did not answer like a language model.")

    def _connection(self) -> http.client.HTTPConnection:
        raise NotImplementedError

    def _headers(self) -> dict[str, str]:
        return {}

    def _post(self, body: bytes, within: float) -> tuple[int, bytes]:
        """One request to the one address in the settings: a redirect is not followed, nor a proxy used."""
        connection = self._connection()
        try:
            try:
                connection.connect()
            except OSError as error:
                raise ModelAway(f"{self._host} cannot be reached: {error}") from None
            connection.sock.settimeout(within)
            headers = {"Content-Type": "application/json"} | self._headers()
            try:
                connection.request("POST", f"{self._url.path}/chat/completions", body, headers)
                answer = connection.getresponse()
                return answer.status, answer.read(_LONGEST_ANSWER)
            except TimeoutError:
                raise ModelError(f"{self.name} did not answer within {within / 60:.2g} minutes.") from None
            except (OSError, http.client.HTTPException) as error:
                # By its name only: http.client puts an answer that it does not understand in the error.
                raise ModelAway(f"{self._host} stopped answering: {type(error).__name__}") from None
        finally:
            connection.close()

    def _refusal(self, status: int, reply: bytes) -> ModelError:
        if status == 429 or status >= 500:
            return ModelAway(f"{self._host} is too busy or not working (status {status}).")
        if status in (401, 403):
            # What the service says here can repeat part of the key.
            return ModelError(f"{self._host} refused the key in WORDFOB_AI_KEY.")
        if status == 404:
            return ModelError(
                f"{self._host} has no model called {self.name} at the address in WORDFOB_AI_URL."
            )
        try:
            said = json.loads(reply)["error"]
            reason = next(said[key] for key in ("code", "type") if said.get(key) in _REASONS)
        except (ValueError, LookupError, TypeError, AttributeError, StopIteration):
            return ModelError(
                f"{self._host} refused the request (status {status}). What it said is left out, because that"
                " can quote a recording."
            )
        return ModelError(f"{self._host} refused the request (status {status}): {reason}.")


class LocalModel(_ChatModel):
    """A model on this computer or a private network, such as Ollama. It never connects anywhere else."""

    provider = "local"
    usual_context_tokens = 4096  # Ollama's own, on a computer with less than 24 GB for it.

    def __init__(self) -> None:
        super().__init__(os.environ.get("WORDFOB_AI_URL") or "http://host.docker.internal:11434/v1")
        if self.name.endswith(("-cloud", ":cloud")):
            raise ModelError(
                f"{self.name} runs on Ollama's own servers. Name a model that is on your computer, or set"
                " WORDFOB_AI_PROVIDER to hosted."
            )
        # An eighth of what it reads at once, which the text it is sent leaves free.
        self._reply_tokens = min(max(self.context_tokens // 8, _LOCAL_TOKENS), _MOST_LOCAL_TOKENS)

    def _connection(self) -> http.client.HTTPConnection:
        kind = _PrivateTlsConnection if self._url.scheme == "https" else _PrivateConnection
        return kind(self._host, self._url.port, timeout=_CONNECT_SECONDS)

    def _choice(self, body: dict[str, Any], within: float, before_each: Callable[[], None]) -> dict[str, Any]:
        within = min(within, _LOCAL_SECONDS)
        if within <= 0:
            raise ModelError(f"{self.name} did not answer in time.")
        deadline = time.monotonic() + within
        # The cap still works when a model has finished its JSON but keeps generating blank lines.
        # A model that thinks first can take ten times as long, and its thoughts use up the context.
        body = body | {"max_tokens": self._reply_tokens, "reasoning_effort": "none"}
        choice = super()._choice(body, within, before_each)
        if choice.get("finish_reason") != "length":
            return choice

        if (left := deadline - time.monotonic()) > 0:
            system, user = body["messages"]
            brief = "\nKeep the answer brief. Write the JSON on one line and stop immediately after it."
            retry = body | {
                "messages": [system | {"content": system["content"] + brief}, user],
                "frequency_penalty": 0.5,
            }
            choice = super()._choice(retry, left, before_each)
            if choice.get("finish_reason") != "length":
                return choice
        raise ModelError(
            f"{self.name} hit the {self._reply_tokens}-token local reply limit before it finished."
        )


class HostedModel(_ChatModel):
    """A company's model, over https, with the person's own key."""

    provider = "hosted"
    usual_context_tokens = 64_000

    def __init__(self) -> None:
        super().__init__(_setting("URL"))
        if self._url.scheme != "https":
            raise ModelError("A hosted model needs an address that starts with https:// in WORDFOB_AI_URL.")
        self._key = _setting("KEY")

    @property
    def host(self) -> str:
        return self._host

    def _schema(self, answer: type[Shape]) -> dict[str, Any]:
        # A hosted model has no reply limit here, and some services refuse a schema that gives lengths.
        return _without_limits(super()._schema(answer))

    def _connection(self) -> http.client.HTTPConnection:
        return http.client.HTTPSConnection(self._host, self._url.port, timeout=_CONNECT_SECONDS)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._key}"}


_PROVIDERS = {kind.provider: kind for kind in (LocalModel, HostedModel)}


def _without_limits(schema: Any) -> Any:
    if isinstance(schema, dict):
        return {key: _without_limits(value) for key, value in schema.items() if key not in _LIMITS}
    return [_without_limits(value) for value in schema] if isinstance(schema, list) else schema


def _setting(name: str) -> str:
    value = os.environ.get(f"WORDFOB_AI_{name}", "").strip()
    if not value:
        raise ModelError(f"WORDFOB_AI_{name} is not set.")
    return value


class _PrivateConnection(http.client.HTTPConnection):
    """Connects to private addresses only, whatever the name in the settings leads to by now."""

    def connect(self) -> None:
        found = socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM)
        private = [address for *_, address in found if _is_private(address[0])]
        if not private:
            raise ModelError(
                f"{self.host} is not on a private network, so nothing was sent. Set"
                " WORDFOB_AI_PROVIDER to hosted if you want a model there."
            )
        failures = []
        for address in private:
            try:
                self.sock = socket.create_connection(address[:2], self.timeout)
                return
            except OSError as error:
                failures.append(error)
        # A computer without IPv6 fails on those addresses for a reason that says nothing.
        raise failures[0]


class _PrivateTlsConnection(http.client.HTTPSConnection, _PrivateConnection):
    """HTTPSConnection.connect begins with that of the next class here, so TLS runs over its socket."""


def _is_private(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return any(ip in network for network in _PRIVATE)
