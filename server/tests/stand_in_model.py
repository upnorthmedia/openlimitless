"""A language model for tests: a server on this computer that speaks Chat Completions."""

import json
import ssl
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import islice, repeat
from pathlib import Path
from typing import Any

type Reply = dict[str, Any] | tuple[int, dict[str, Any]] | bytes
"""What the model writes, or a status with the whole answer, or what it sends in place of HTTP."""


class StandInModel:
    """Answers with what `reply` makes of the text it is sent, and keeps every request."""

    def __init__(self, reply: Callable[[str], Reply], certificate: Path | None = None) -> None:
        self.reply = reply
        self.played: set[str] = set()
        """The voices it says are from a TV, when it is asked whose they are. Such as "speaker_2"."""
        self.is_program = False
        """What it says when it is asked whether all of a recording is a TV."""
        self.was_on = ""
        """What it says the show was about that was on before the owner spoke, when it is asked about that
        opening. Without it, people were there."""
        self.stretches: list[tuple[int, str]] = []
        """Where people and something played take over from each other: the first line, and which of the two,
        "people" or "played". Without any, there are only people."""
        self.is_pieces = False
        """What it says when it is asked whether what little is left beside something played is no talk."""
        self.really_there: set[int] = set()
        """The lines that people said, when it is asked about single ones beside something played."""
        self.to_dos: Callable[[str], list[dict[str, Any]]] = lambda _: []
        """The tasks it finds in the lines it is sent, when it is asked for them. See `to_do`."""
        self._listed: list[dict[str, Any]] = []
        self._judged: dict[str, Any] = {}
        self.requests: list[dict[str, Any]] = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        if certificate:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(certificate)
            self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        scheme = "https" if certificate else "http"
        # localhost can send clients to another listener on ::1.
        host, port = self.server.server_address
        self.url = f"{scheme}://{host}:{port}/v1"

    def __enter__(self) -> "StandInModel":
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self.server.shutdown()
        self.server.server_close()

    @property
    def writing(self) -> list[dict[str, Any]]:
        """The requests for a title, a summary, chapters or a recap: not for voices or to-dos."""
        return [
            request
            for request in self.requests
            if not asks_for_voices(request["body"]) and not asks_for_to_dos(request["body"])
        ]

    @property
    def texts(self) -> list[str]:
        """What it was sent, one for each request."""
        return [request["body"]["messages"][-1]["content"] for request in self.requests]

    @property
    def written_about(self) -> list[str]:
        """What it was given to write about, one for each request of `writing`."""
        return [request["body"]["messages"][-1]["content"] for request in self.writing]

    def reply_to(self, body: dict[str, Any]) -> Reply:
        if asks_for_voices(body):
            return self.reply_about_voices(_properties(body))
        text = body["messages"][-1]["content"]
        if asks_for_to_dos(body):
            return self.reply_about_to_dos(body, text)
        reply = self.reply(text)
        if "sentences" in _properties(body) and isinstance(reply, dict) and "text" in reply:
            # A recap is asked for sentence by sentence, and most tests write one.
            return {"others": "nobody", "sentences": [reply["text"]]}
        if "talks" in _properties(body) and isinstance(reply, dict) and "summary" in reply:
            return {"talks": [], **reply}
        return reply

    def reply_about_voices(self, asked: set[str]) -> Reply:
        """First where something played, then single lines, each voice or all, and what is left."""
        if "stretches" in asked:
            sources = {source for _, source in self.stretches}
            kind = "both" if len(sources) > 1 else "only played" if sources == {"played"} else "only people"
            stretches = [{"first": first, "about": "", "source": source} for first, source in self.stretches]
            return {"all_of_it": "", "kind": kind, "stretches": stretches}
        if asked == {"things", "source"}:
            return {"things": [], "source": "pieces" if self.is_pieces else "talk"}
        if asked == {"about", "source"}:
            return {"about": self.was_on, "source": "a program" if self.was_on else "real people"}
        if asked == {"source"}:
            return {"source": "a program" if self.is_program else "real people"}
        if all(name.startswith("line_") for name in asked):
            there = {f"line_{number}" for number in self.really_there}
            return {line: {"fits": "", "source": "there" if line in there else "played"} for line in asked}
        return {
            voice: {"says": "", "source": "broadcast" if voice in self.played else "there"} for voice in asked
        }

    def reply_about_to_dos(self, body: dict[str, Any], text: str) -> Reply:
        """First it lists where they were said, then it is asked about each line by itself, three times."""
        if _properties(body) == {"tasks"}:
            self._listed = self.to_dos(text)
            return {"tasks": [{"line": task["line"], "quote": task["quote"]} for task in self._listed]}
        if "scene" in _properties(body):
            return {"scene": "", "source": self._judged["source"]}
        line, _, quote = (
            text.rpartition("The line: ")[2]
            .partition("\nThe task: ")[0]
            .partition("\nJudge only these words of it: ")
        )
        number = int(line[1 : line.index("]")])
        task = next(
            task for task in self._listed if quote == task["quote"] or (not quote and task["line"] == number)
        )
        self._judged = task
        return {name: task[name] for name in _properties(body)}

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        model = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                model.requests.append({"path": self.path, "key": self.headers["Authorization"], "body": body})
                reply = model.reply_to(body)
                if isinstance(reply, bytes):
                    self.wfile.write(reply)
                    return
                status, answer = reply if isinstance(reply, tuple) else (200, said(reply))
                self.send_response(status)
                for name, value in answer.pop("headers", {}).items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(json.dumps(answer).encode())

            def log_message(self, *_: object) -> None:
                pass

        return Handler


def asks_for_voices(body: dict[str, Any]) -> bool:
    """Whether it is to tell a TV from people, which comes before a summary."""
    names = _properties(body)
    return bool(names & {"stretches", "things"} or names == {"about", "source"}) or (
        bool(names) and all(name == "source" or name.startswith(("speaker_", "line_")) for name in names)
    )


def asks_for_to_dos(body: dict[str, Any]) -> bool:
    """Whether it is to list what may be a to-do, or to judge one line of those."""
    return _properties(body) in (
        {"tasks"},
        {"about", "says", "who", "when", "how_sure", "task"},
        {"promise", "status", "is_clear"},
        {"scene", "source"},
    )


def to_do(
    text: str,
    line: int,
    quote: str,
    who: str = "Me",
    when: str = "later",
    how_sure: str = "definite",
    status: str = "still to do",
    is_clear: str = "yes",
    source: str = "real talk",
    says: str = "own plan",
) -> dict[str, Any]:
    """A task as the model is asked to describe it, in all its answers."""
    return {
        "line": line,
        "quote": quote,
        "about": "",
        "says": says,
        "who": who,
        "when": when,
        "how_sure": how_sure,
        "task": text,
        "promise": quote,
        "status": status,
        "is_clear": is_clear,
        "source": source,
    }


def _properties(body: dict[str, Any]) -> set[str]:
    return set(body["response_format"]["json_schema"]["schema"]["properties"])


def blank_tail(body: dict[str, Any], content: dict[str, Any]) -> Reply:
    """A model that keeps generating newlines until the request's token limit stops it."""
    limit = body.get("max_tokens")
    if not isinstance(limit, int) or not 0 < limit <= 600:
        return 400, {"error": {"message": "The test model needs a cap to stop generating."}}
    return 200, said(json.dumps(content) + "".join(islice(repeat("\n"), limit)), "length")


def said(content: dict[str, Any] | str, finish_reason: str = "stop") -> dict[str, Any]:
    """An answer as Ollama 0.40 wraps it."""
    text = content if isinstance(content, str) else json.dumps(content)
    message = {"role": "assistant", "content": text}
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "model": "stand-in",
        "choices": [{"index": 0, "message": message, "finish_reason": finish_reason}],
    }
