"""A small in-memory cache for answers that many users share (Community, What's buzzing).

Production runs one gunicorn worker, so one process-wide cache per app is enough. Each app (and so each test)
gets its own. Entries live CACHE_SECONDS (app config PUBLIC_CACHE_SECONDS overrides it; 0 turns caching off)
and at most MAX_ENTRIES are kept, the least recently used going first.

Only cache what is the same for everyone who sends the same key: anything that depends on the viewer must be in
the key or added to the answer after it comes out of the cache. Cached values are shared, so never change one.
"""
import threading
import time
from collections import OrderedDict

from flask import current_app

CACHE_SECONDS = 60
MAX_ENTRIES = 300


class TTLCache:
    def __init__(self, seconds: float = CACHE_SECONDS, max_entries: int = MAX_ENTRIES):
        self.seconds, self.max_entries = seconds, max_entries
        self._items: OrderedDict = OrderedDict()
        self._lock = threading.Lock()

    def get_or_build(self, key, build):
        if self.seconds <= 0:
            return build()
        now = time.monotonic()
        with self._lock:
            hit = self._items.get(key)
            if hit is not None and hit[0] > now:
                self._items.move_to_end(key)
                return hit[1]
        value = build()  # outside the lock: two requests at once may both build, which is harmless
        with self._lock:
            self._items[key] = (time.monotonic() + self.seconds, value)
            self._items.move_to_end(key)
            while len(self._items) > self.max_entries:
                self._items.popitem(last=False)
        return value

    def clear(self):
        with self._lock:
            self._items.clear()

    def __len__(self):
        return len(self._items)


def shared() -> TTLCache:
    """This app's cache."""
    cache = current_app.extensions.get("moodbee_cache")
    if cache is None:
        seconds = current_app.config.get("PUBLIC_CACHE_SECONDS", CACHE_SECONDS)
        cache = current_app.extensions.setdefault("moodbee_cache", TTLCache(seconds))
    return cache


def cached(key, build):
    return shared().get_or_build(key, build)


def clear_all():
    """Empty this app's cache (for scripts and tests; needs an app context)."""
    cache = current_app.extensions.get("moodbee_cache")
    if cache is not None:
        cache.clear()
