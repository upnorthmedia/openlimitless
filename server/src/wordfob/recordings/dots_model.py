"""Makes the file that speech.cpp reads from dots.scribe-mini as its maker publishes it.

Nobody publishes such a file. speech.cpp has a script for it, which needs PyTorch and 17 GB on the disk. This
writes the same weights, byte for byte, without PyTorch and with room for 7.2 GB. Its numbers are 8 bits long,
which is half of the original's size.
"""

import hashlib
import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import numpy as np

log = logging.getLogger("wordfob.engine")

REPOSITORY = "dots-studio/dots.scribe-mini"
REVISION = "4bff64777bedc9154346bfe188262676272f6906"
# By SHA-256.
_FILES = {
    "model.safetensors": "519dff27b7201d603511f6ff4b0147b9ada6efac99f99fed66ba0f10db73cb82",
    "tokenizer_config.json": "4942d005604266809309cabc9f4e9cb89ce855d59b14681fdc0e1cc62ea26c4c",
    "vocab.json": "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910",
    "merges.txt": "8831e4f1a044471340f7c0a83d7bd71306a5b867e95fd870f74d0c5308a904d5",
}
# What an answer may have at most, by the model's maker.
MOST_TOKENS = 22_000
_ENCODER_LAYERS, _DECODER_LAYERS = 24, 28
# How many rows of a table of numbers are held at once. The largest table has 151,936.
_ROWS = 8192


def dots_model() -> Path:
    """Where the file is on disk. It is made the first time, from a download of 4.7 GB."""
    from huggingface_hub.constants import HF_HOME

    folder = Path(HF_HOME) / "wordfob"
    # The revision in the name, so that another one is another file.
    made = folder / f"dots.scribe-mini-{REVISION[:8]}-Q8_0.gguf"
    if made.exists():
        return made
    folder.mkdir(parents=True, exist_ok=True)
    with _alone(folder / "dots.scribe-mini.lock"):
        if not made.exists():
            log.info("Downloading dots.scribe-mini, 4.7 GB, to make a file of 2.5 GB from it")
            source = _download(folder / "dots.scribe-mini")
            unfinished = made.with_suffix(".part")
            write_model(source, unfinished)
            unfinished.rename(made)
            for name in _FILES:
                (source / name).unlink()
    return made


@contextmanager
def _alone(lock: Path) -> Iterator[None]:
    """Holds the lock file. Of several workers that start at once, one makes the model and the rest wait."""
    from fcntl import LOCK_EX, flock

    with lock.open("w") as file:
        flock(file, LOCK_EX)
        yield


def _download(folder: Path) -> Path:
    from huggingface_hub import hf_hub_download

    for name, sha256 in _FILES.items():
        file = Path(hf_hub_download(REPOSITORY, name, revision=REVISION, local_dir=folder))
        with file.open("rb") as content:
            found = hashlib.file_digest(content, "sha256").hexdigest()
        if found != sha256:
            file.unlink()
            raise ValueError(f"{name} of {REPOSITORY} is not the file it should be: its SHA-256 is {found}")
    return folder


def write_model(source: Path, made: Path) -> None:
    """Writes the file from the ones in the source folder."""
    from gguf import GGMLQuantizationType, GGUFWriter

    writer = GGUFWriter(made, "qwen3-asr")
    _describe(writer, source)
    window = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(400) / 400)).astype(np.float32)
    given = {"frontend.window": window, "frontend.filterbank": _mel_filters()}
    for name, table in given.items():
        writer.add_tensor_info(name, table.shape, table.dtype, table.nbytes)
    weights = _Weights(source / "model.safetensors")
    types = {}
    for name, original in _names():
        shape = weights.shape(original)
        # As speech.cpp's own `quantize` has it: tables in 8 bits, the first layers' filters in 16, and
        # what is a single row as it is.
        kind = {1: GGMLQuantizationType.F32, 2: GGMLQuantizationType.Q8_0, 4: GGMLQuantizationType.F16}[
            len(shape)
        ]
        types[name] = kind
        row = _row_bytes(shape[-1], kind)
        writer.add_tensor_info(
            name, shape, np.dtype(np.float32), int(np.prod(shape[:-1], dtype=int)) * row, raw_dtype=kind
        )
    writer.write_header_to_file()
    writer.write_kv_data_to_file()
    writer.write_ti_data_to_file()
    for table in given.values():
        writer.write_tensor_data(table)
    for name, original in _names():
        writer.write_tensor_data(weights.read(original, types[name]))
    writer.close()
    if weights.unread:
        raise ValueError(f"dots.scribe-mini has parts nobody asked for: {sorted(weights.unread)[:5]}")


def _describe(writer: Any, source: Path) -> None:
    from gguf import GGML_QUANT_VERSION, GGUFValueType, LlamaFileType

    writer.add_name("dots.scribe-mini")
    writer.add_organization("dots-studio")
    writer.add_basename("dots.scribe-mini")
    writer.add_size_label("1.7B")
    writer.add_license("apache-2.0")
    writer.add_source_repo_url(f"https://huggingface.co/{REPOSITORY}")
    writer.add_source_url(f"https://huggingface.co/{REPOSITORY}/tree/{REVISION}")
    writer.add_file_type(LlamaFileType.MOSTLY_Q8_0)
    writer.add_quantization_version(GGML_QUANT_VERSION)
    writer.add_languages(["en", "zh"])
    writer.add_uint32("speech.layout", 2)
    writer.add_string("speech.requires", "0.21.0")
    writer.add_string("speech.task", "recognition")
    writer.add_uint32("speech.sample_rate", 16000)
    writer.add_string("speech.language_use", "checked")

    prefix = "qwen3-asr."
    writer.add_string(f"{prefix}variant", "tm2s")
    added = json.loads((source / "tokenizer_config.json").read_text("utf-8"))["added_tokens_decoder"]
    names = {number: text for text, number in json.loads((source / "vocab.json").read_text("utf-8")).items()}
    names |= {int(number): token["content"] for number, token in added.items()}
    merges = (source / "merges.txt").read_text("utf-8").splitlines()
    for key, values, kind in (
        ("language_names", ["English", "Chinese"], GGUFValueType.STRING),
        ("tokenizer.tokens", [names[number] for number in range(len(names))], GGUFValueType.STRING),
        (
            "tokenizer.merges",
            [merge for merge in merges if merge and not merge.startswith("#version")],
            GGUFValueType.STRING,
        ),
        ("tokenizer.added_ids", sorted(map(int, added)), GGUFValueType.INT32),
        (
            "tokenizer.special_ids",
            sorted(int(number) for number, token in added.items() if token["special"]),
            GGUFValueType.INT32,
        ),
        ("generation.eos_ids", [151643, 151645], GGUFValueType.INT32),
    ):
        writer.add_key_value(prefix + key, values, GGUFValueType.ARRAY, sub_type=kind)
    # What the maker's own program asks the model. In other words it answers worse.
    prompts = Path(__file__).parent / "dots_prompts"
    system, user = ((prompts / name).read_text("utf-8").rstrip("\n") for name in ("system.txt", "user.txt"))
    for key, text in {
        "before_context": f"<|im_start|>system\n{system}",
        "before_audio": "<|im_end|>\n<|im_start|>user\n<|audio_start|>",
        "after_audio": f"<|audio_end|>{user}<|im_end|>\n<|im_start|>assistant\n",
        "audio_token": "<|audio_pad|>",
        "language_prefix": "language ",
        "asr_text": "<asr_text>",
    }.items():
        writer.add_string(f"{prefix}prompt.{key}", text)
    # The model's own, in config.json, preprocessor_config.json and generation_config.json.
    for key, number in {
        "frontend.n_fft": 400, "frontend.hop_length": 160, "frontend.n_mels": 128,
        "audio.min_samples": 8000, "audio.max_samples": 19_200_000,
        "audio.split_search_samples": 80_000, "audio.split_window_samples": 1600,
        "encoder.d_model": 1024, "encoder.num_layers": _ENCODER_LAYERS,
        "encoder.num_heads": 16, "encoder.ffn_dim": 4096,
        "encoder.chunk_frames": 100, "encoder.window_frames": 800,
        "generation.max_new_tokens": MOST_TOKENS,
        "output.repetition_threshold": 20, "output.repetition_max_period": 20,
        "decoder.hidden_size": 2048, "decoder.intermediate_size": 6144,
        "decoder.num_hidden_layers": _DECODER_LAYERS, "decoder.num_attention_heads": 16,
        "decoder.num_key_value_heads": 8, "decoder.head_dim": 128,
        "decoder.vocab_size": 151_936, "decoder.max_position_embeddings": 81_920,
    }.items():  # fmt: skip
        writer.add_uint32(prefix + key, number)
    for key, number in {
        "frontend.log_floor": 1e-10, "frontend.dynamic_range": 8.0, "frontend.log_offset": 4.0,
        "frontend.log_divisor": 4.0, "encoder.norm_eps": 1e-5, "encoder.max_timescale": 10_000.0,
        "decoder.rms_norm_eps": 1e-6, "decoder.rope_theta": 1_000_000.0,
    }.items():  # fmt: skip
        writer.add_float32(prefix + key, number)


def _names() -> Iterator[tuple[str, str]]:
    """What each part of the model is called in the new file and in the original, in the new one's order."""
    encoder, both = "thinker.audio_tower.", ("weight", "bias")
    for number in (1, 2, 3):
        yield from ((f"enc.conv.{number}.{end}", f"{encoder}conv2d{number}.{end}") for end in both)
    yield "enc.conv_out.weight", f"{encoder}conv_out.weight"
    for layer in range(_ENCODER_LAYERS):
        for name, original in (
            ("attn_norm", "self_attn_layer_norm"), ("attn_q", "self_attn.q_proj"),
            ("attn_k", "self_attn.k_proj"), ("attn_v", "self_attn.v_proj"),
            ("attn_out", "self_attn.out_proj"), ("ffn_norm", "final_layer_norm"),
            ("ffn_up", "fc1"), ("ffn_down", "fc2"),
        ):  # fmt: skip
            for end in both:
                yield f"enc.blk.{layer}.{name}.{end}", f"{encoder}layers.{layer}.{original}.{end}"
    yield from ((f"enc.norm.{end}", f"{encoder}ln_post.{end}") for end in both)
    for number in (1, 2):
        yield from ((f"proj.{number}.{end}", f"{encoder}proj{number}.{end}") for end in both)
    decoder = "thinker.model."
    yield "dec.token_embd", f"{decoder}embed_tokens.weight"
    yield "dec.output", "thinker.lm_head.weight"
    for layer in range(_DECODER_LAYERS):
        for name, original in (
            ("attn_norm", "input_layernorm"), ("ffn_norm", "post_attention_layernorm"),
            ("attn_q", "self_attn.q_proj"), ("attn_k", "self_attn.k_proj"),
            ("attn_v", "self_attn.v_proj"), ("attn_o", "self_attn.o_proj"),
            ("attn_q_norm", "self_attn.q_norm"), ("attn_k_norm", "self_attn.k_norm"),
            ("ffn_gate", "mlp.gate_proj"), ("ffn_up", "mlp.up_proj"), ("ffn_down", "mlp.down_proj"),
        ):  # fmt: skip
            yield f"dec.blk.{layer}.{name}", f"{decoder}layers.{layer}.{original}.weight"
    yield "dec.norm", f"{decoder}norm.weight"


class _Weights:
    """The numbers in a safetensors file. They stay on the disk until they are read."""

    def __init__(self, file: Path) -> None:
        with file.open("rb") as content:
            length = int.from_bytes(content.read(8), "little")
            self._parts = json.loads(content.read(length))
        self._parts.pop("__metadata__", None)
        self._bytes = np.memmap(file, np.uint8, "r", offset=8 + length)
        self.unread = set(self._parts)

    def shape(self, name: str) -> tuple[int, ...]:
        return tuple(self._parts[name]["shape"])

    def read(self, name: str, kind: Any) -> np.ndarray:
        """All of a part, as the kind of number the new file has it in. A few rows are converted at a time."""
        from gguf.quants import quantize

        part = self._parts[name]
        if part["dtype"] != "BF16":
            raise ValueError(f"{name} is {part['dtype']} and should be BF16")
        self.unread.remove(name)
        start, end = part["data_offsets"]
        original = self._bytes[start:end].view("<u2").reshape(self.shape(name))
        # These numbers are the upper half of the usual 32 bits.
        rows = (
            (original[first : first + _ROWS].astype("<u4") << 16).view("<f4")
            for first in range(0, len(original), _ROWS)
        )
        return np.concatenate([quantize(some, kind) for some in rows])


def _row_bytes(length: int, kind: Any) -> int:
    from gguf import GGML_QUANT_SIZES

    numbers, size = GGML_QUANT_SIZES[kind]
    return length // numbers * size


def _mel_filters() -> np.ndarray:
    """How much each of 201 frequencies up to 8 kHz counts for each of 128 pitches, as Whisper has it."""
    from faster_whisper.feature_extractor import FeatureExtractor

    return np.ascontiguousarray(FeatureExtractor.get_mel_filters(16_000, 400, 128), np.float32)
