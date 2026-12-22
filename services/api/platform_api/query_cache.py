"""Optional, bounded, in-process reuse of exact semantic query vectors."""

import hmac
import json
import secrets
import time
from array import array
from collections import OrderedDict
from threading import Lock


class QueryEmbeddingCache:
    """Store only keyed digests and vectors, never text or retrieval results."""

    def __init__(self, *, capacity=512, max_bytes=4 * 1024 * 1024, ttl=120, clock=time.monotonic):
        self._capacity = capacity
        self._max_bytes = max_bytes
        self._ttl = ttl
        self._clock = clock
        self._secret = secrets.token_bytes(32)
        self._entries = OrderedDict()
        self._bytes = 0
        self._lock = Lock()

    def key(self, assistant_id, base_url, model, query):
        payload = json.dumps([assistant_id, base_url, model, query], ensure_ascii=False).encode()
        return hmac.digest(self._secret, payload, "sha256")

    def _remove(self, key):
        _, vector = self._entries.pop(key)
        self._bytes -= len(vector) * vector.itemsize

    def get(self, key):
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            expires, vector = entry
            if expires <= self._clock():
                self._remove(key)
                return None
            self._entries.move_to_end(key)
            return vector.tolist()

    def remember(self, key, vector):
        # Float64 preserves the ranking inputs without storing Python float objects.
        packed = array("d", vector)
        size = len(packed) * packed.itemsize
        if size > self._max_bytes or not self._capacity:
            return
        with self._lock:
            now = self._clock()
            for expired in [k for k, (expiry, _) in self._entries.items() if expiry <= now]:
                self._remove(expired)
            if key in self._entries:
                self._remove(key)
            self._entries[key] = (now + self._ttl, packed)
            self._bytes += size
            while len(self._entries) > self._capacity or self._bytes > self._max_bytes:
                self._remove(next(iter(self._entries)))
