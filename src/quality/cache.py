"""Bounded store for assembled answers.

Keys are the four values a caller asks with.  A full store drops its least
recently used resident when a fresh key arrives; capacity zero keeps nothing.

An answer never hands out its own rows: every fetch and every store copies, so
a caller that mutates a returned answer cannot move the resident or bias a
later question.
"""

from __future__ import annotations

from collections import OrderedDict


class Cache:
    """A small key/value store with a resident cap."""

    def __init__(self, capacity=6):
        self.capacity = max(0, int(capacity))
        self._data = OrderedDict()
        self.hits = 0
        self.misses = 0

    def fetch(self, key):
        if key in self._data:
            self.hits += 1
            self._data.move_to_end(key)
            return [dict(row) for row in self._data[key]]
        self.misses += 1
        return None

    def store(self, key, rows):
        if self.capacity <= 0:
            return
        if key not in self._data and len(self._data) >= self.capacity:
            self._data.popitem(last=False)
        self._data[key] = [dict(row) for row in rows]

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}

    def keys(self):
        return list(self._data)
