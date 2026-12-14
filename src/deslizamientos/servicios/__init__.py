"""Servicios de la aplicación desacoplados de Streamlit.

Provee:
- ``@memo(ttl=..., maxsize=...)``: caché en memoria basada en ``cachetools.TTLCache`` con
  bloqueo por clave para evitar cálculo duplicado ante peticiones simultáneas.
- ``GEE_SEMAPHORE`` / ``gee_slot()``: semáforo global que limita a 6 las llamadas
  simultáneas a Google Earth Engine.
"""

from __future__ import annotations

import functools
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, TypeVar

from cachetools import TTLCache

CACHE_TTL_S = 6 * 3600
TILE_TTL_S = 2 * 3600
MAX_CONCURRENT_GEE = 6

GEE_SEMAPHORE = threading.Semaphore(MAX_CONCURRENT_GEE)

T = TypeVar("T")

_REGISTERED_CACHES: list[tuple[TTLCache[Any, Any], threading.Lock]] = []


@contextmanager
def gee_slot() -> Iterator[None]:
    """Limita la concurrencia contra Earth Engine a ``MAX_CONCURRENT_GEE`` hilos."""
    GEE_SEMAPHORE.acquire()
    try:
        yield
    finally:
        GEE_SEMAPHORE.release()


def _make_key(args: tuple[Any, ...], kwargs: dict[str, Any]) -> Any:
    if not kwargs:
        return args
    return (args, tuple(sorted(kwargs.items())))


def memo(
    ttl: float = CACHE_TTL_S,
    maxsize: int = 256,
) -> Callable[[Callable[..., T]], Callable[..., T]]:
    """Decorador de caché TTL en memoria con bloqueo por clave (thread-safe).

    Si dos hilos invocan la función al mismo tiempo con los mismos argumentos,
    el segundo espera al primero y reutiliza el resultado ya calculado.
    """

    def decorate(fn: Callable[..., T]) -> Callable[..., T]:
        cache: TTLCache[Any, Any] = TTLCache(maxsize=maxsize, ttl=ttl)
        master_lock = threading.Lock()
        key_locks: dict[Any, threading.Lock] = {}
        _REGISTERED_CACHES.append((cache, master_lock))

        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> T:
            key = _make_key(args, kwargs)
            try:
                hash(key)
            except TypeError:
                return fn(*args, **kwargs)

            with master_lock:
                if key in cache:
                    return cache[key]
                klock = key_locks.setdefault(key, threading.Lock())

            with klock:
                with master_lock:
                    if key in cache:
                        return cache[key]
                value = fn(*args, **kwargs)
                with master_lock:
                    cache[key] = value
                    key_locks.pop(key, None)
                return value

        def clear_cache() -> None:
            with master_lock:
                cache.clear()
                key_locks.clear()

        wrapper.clear_cache = clear_cache  # type: ignore[attr-defined]
        wrapper._cache = cache  # type: ignore[attr-defined]
        return wrapper

    return decorate


def clear_all_caches() -> None:
    """Vacía todas las cachés en memoria registradas con ``@memo``."""
    for cache, lock in _REGISTERED_CACHES:
        with lock:
            cache.clear()
