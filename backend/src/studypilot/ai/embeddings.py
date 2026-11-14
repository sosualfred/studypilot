"""Local embeddings (ARCHITECTURE.md 3, ADR-009): FastEmbed `BAAI/bge-base-en-v1.5`, 768
dimensions, on CPU. Course text never leaves the machine for indexing. Models load lazily, so a
process that never embeds never pays for them."""

import multiprocessing
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from functools import cache
from typing import TYPE_CHECKING

from studypilot.core.config import get_settings

if TYPE_CHECKING:
    from fastembed import TextEmbedding
    from tokenizers import Tokenizer

MODEL = "BAAI/bge-base-en-v1.5"
DIMENSIONS = 768
MAX_TOKENS = 512  # the model's window; longer text is cut before embedding
BATCH = 16  # 64 full-window passages took over 3.5 GB; 16 peak at 1.2 GB


@cache
def _model() -> "TextEmbedding":
    from fastembed import TextEmbedding

    return TextEmbedding(MODEL, cache_dir=get_settings().fastembed_cache)


@cache
def _tokenizer() -> "Tokenizer":
    from tokenizers import Tokenizer

    return Tokenizer.from_pretrained(MODEL)  # pyright: ignore[reportUnknownMemberType]


def count_tokens(text: str) -> int:
    """Tokens as the embedding model counts them, without its special tokens."""
    return len(_tokenizer().encode(text, add_special_tokens=False).ids)


def embed_passages(texts: list[str]) -> list[list[float]]:
    """Chunks to index, in batches of 16."""
    return [v.tolist() for v in _model().passage_embed(texts, batch_size=BATCH)]


def embed_query(text: str) -> list[float]:
    """A search query; bge prefixes queries differently from passages."""
    return next(iter(_model().query_embed(text))).tolist()


def isolated[T](fn: Callable[..., T], *args: object) -> T:
    """`fn(*args)` in a process of its own, for Docling and the embedder in the worker: their
    models and memory go back to the system when it exits, and a file that runs it out of memory
    gets that process killed (BrokenProcessPool here), not the worker."""
    with ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn")) as pool:
        return pool.submit(fn, *args).result()
