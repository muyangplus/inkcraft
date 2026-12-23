"""Keep the many small matrix products of stroke matching and style training on one thread."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
import threading
from typing import Any

try:
    from threadpoolctl import ThreadpoolController
except ImportError:  # an installation from before this was needed: slower, same strokes
    ThreadpoolController = None

_lock = threading.RLock()


@lru_cache(maxsize=1)
def _controller() -> Any:
    return ThreadpoolController()  # scans the loaded libraries, so only once


@contextmanager
def single_blas_thread() -> Iterator[None]:
    """Run BLAS on one thread meanwhile.

    On matrices this small the threads spend their time waiting for each other: on 22 cores, one
    thread takes 0.02 s per character where the default takes seconds. The limit belongs to the
    process and only the thread that set it can lift it, so one caller has it at a time.
    """
    if ThreadpoolController is None:
        yield
        return
    with _lock, _controller().limit(limits=1, user_api="blas"):
        yield
