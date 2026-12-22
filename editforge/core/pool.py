"""Doing things side by side, with the answers in order."""

from __future__ import annotations

import os
import queue
import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Iterable, Iterator, Optional, TypeVar

A = TypeVar("A")
B = TypeVar("B")


def hands(most: int = 4) -> int:
    """How many things to do side by side: the processor's threads, at most ``most``."""
    return max(1, min(most, os.cpu_count() or 2))


def in_order(fn: Callable[[A], B], items: Iterable[A], workers: Optional[int] = None) -> Iterator[B]:
    """fn(item) for every item, several at a time, given back in their own order. Never more than a few ahead of the reader, so
    a long movie does not fill the memory. An error comes out at its own item; leaving early stops what has not begun."""
    n = workers or hands()
    todo = iter(items)
    waiting: "deque[Any]" = deque()
    pool = ThreadPoolExecutor(max_workers=n, thread_name_prefix="editforge-pool")
    try:
        for x in todo:
            waiting.append(pool.submit(fn, x))
            if len(waiting) > n:
                yield waiting.popleft().result()
        while waiting:
            yield waiting.popleft().result()
    finally:
        for f in waiting:
            f.cancel()
        pool.shutdown(wait=True)


_END = object()


def ahead(it: Iterator[A], most: int = 8) -> Iterator[A]:
    """The same things, fetched on a thread of their own up to ``most`` ahead: reading goes on while the reader thinks."""
    q: "queue.Queue[Any]" = queue.Queue(maxsize=max(1, most))
    stop = threading.Event()

    def put(x: Any) -> bool:
        while not stop.is_set():
            try:
                q.put(x, timeout=0.1)
                return True
            except queue.Full:
                pass
        return False

    def work() -> None:
        try:
            for x in it:
                if not put((x, None)):
                    break
            else:
                put((_END, None))
        except BaseException as exc:  # noqa: BLE001 - given to the reader
            put((_END, exc))
        finally:
            close = getattr(it, "close", None)
            if close:
                close()
    t = threading.Thread(target=work, name="editforge-ahead", daemon=True)
    t.start()
    try:
        while True:
            x, exc = q.get()
            if exc is not None:
                raise exc
            if x is _END:
                return
            yield x
    finally:
        stop.set()
        t.join(timeout=30)
