"""What turns text into a vector, so that texts that mean alike lie close together.

The worker and the API both load it, on the CPU: one for what was said, one for what is searched for.

The Dockerfile runs this file by itself to put the model in the image, so it imports nothing of
wordfob.
"""

import os
from functools import cache
from threading import Lock
from typing import Any, Protocol

import numpy as np

_REPOSITORY = "hotchpotch/bekko-embedding-v1-a8m"
# A full commit, so these files never change, and once they are on disk nothing calls out for them.
_REVISION = "c721113d59a1d91b447450324f51c4b3332c924a"
_MOST_TOKENS = 512


class Embedder(Protocol):
    name: str
    """Stored with every vector. Vectors of another name are made again, and never compared."""
    furthest: float
    """The cosine distance beyond which two texts have nothing to do with each other."""

    def embed(self, texts: list[str]) -> np.ndarray:
        """One row for each text, of length 1."""
        ...


class Bekko:
    """A small model that reads over a hundred languages, and finds a text in one with words of another."""

    name = f"{_REPOSITORY}@{_REVISION[:12]}"
    # Measured on everyday talk: it kept 34 of 36 paraphrases and refused 20 of 24 searches for
    # things nobody had said.
    furthest = 0.73

    def __init__(self) -> None:
        self._loading = Lock()
        self._parts: tuple[Any, Any] | None = None

    def embed(self, texts: list[str]) -> np.ndarray:
        tokenizer, model = self._loaded()
        read = tokenizer.encode_batch(texts)
        mask = np.array([text.attention_mask for text in read], np.int64)
        tokens = np.array([text.ids for text in read], np.int64)
        [states] = model.run(None, {"input_ids": tokens, "attention_mask": mask})
        vectors = (states * mask[:, :, None]).sum(axis=1)
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)

    def _loaded(self) -> tuple[Any, Any]:
        """The tokenizer and the model, read from disk for the first text and kept."""
        # Two first searches at once would otherwise each load a copy.
        with self._loading:
            if not self._parts:
                self._parts = self._load()
            return self._parts

    def _load(self) -> tuple[Any, Any]:
        import onnxruntime
        from tokenizers import Tokenizer

        model, tokenizer_file = files()
        tokenizer = Tokenizer.from_file(tokenizer_file)
        tokenizer.enable_truncation(_MOST_TOKENS)
        tokenizer.enable_padding()
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = min(os.cpu_count() or 1, 4)
        # Otherwise its threads keep a core busy for a while after each search.
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        return tokenizer, onnxruntime.InferenceSession(model, options, providers=["CPUExecutionProvider"])


def files() -> list[str]:
    """Where the model and its tokenizer are on disk, downloaded if they are not there yet."""
    from huggingface_hub import hf_hub_download

    # The image names the folder it brings the model in apart, so that it never passes for a setting.
    folder = os.environ.get("WORDFOB_EMBEDDING_FOLDER") or os.environ.get("WORDFOB_BUNDLED_EMBEDDING_FOLDER")
    return [
        hf_hub_download(_REPOSITORY, name, revision=_REVISION, cache_dir=folder)
        for name in ("onnx/model.onnx", "tokenizer.json")
    ]


@cache
def load_embedder() -> Embedder:
    return Bekko()


if __name__ == "__main__":
    print(*files(), sep="\n")
