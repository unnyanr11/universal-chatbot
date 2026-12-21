"""Bounded, process-local index of previously saved, same-user AI answers.

No prompts or answer text are retained here. The normal conversation record
remains authoritative for deletion, redaction and permissions.
"""

import hmac
import json
import secrets
import time
from collections import OrderedDict
from threading import Lock

from sqlalchemy import select

from .database import AnswerFeedback, AssistantProvider, Conversation, Message


class AnswerCache:
    def __init__(self, capacity=1024, ttl=600, clock=time.monotonic):
        self._capacity = capacity
        self._ttl = ttl
        self._clock = clock
        self._secret = secrets.token_bytes(32)
        self._entries: OrderedDict[bytes, tuple[float, str]] = OrderedDict()
        self._lock = Lock()
        self._default_provider = None
        self._default_epoch = ""

    def key(self, db, assistant_id, user_id, version, evidence, provider, prompt):
        row = db.get(AssistantProvider, assistant_id)
        # Include actual operational routing and revision; no credential or prompt
        # is stored in the index. Inherited providers are bound to their instance.
        if row is None:
            with self._lock:
                if self._default_provider is not provider:
                    self._default_provider = provider
                    self._default_epoch = secrets.token_hex(16)
                default_epoch = self._default_epoch
        routing = [
            row.revision if row else None,
            row.encrypted_key if row else default_epoch,
            type(provider).__qualname__,
            getattr(provider, "name", ""),
            getattr(provider, "model", ""),
            getattr(provider, "base_url", ""),
            getattr(provider, "max_tokens", None),
            getattr(provider, "token_parameter", ""),
        ]
        payload = json.dumps(
            [
                assistant_id,
                user_id,
                version,
                [item["chunk_id"] for item in evidence],
                routing,
                prompt,
            ],
            ensure_ascii=False,
        ).encode()
        return hmac.digest(self._secret, payload, "sha256")

    def get(self, key):
        with self._lock:
            entry = self._entries.get(key)
            if not entry:
                return None
            if entry[0] <= self._clock():
                self._entries.pop(key)
                return None
            self._entries.move_to_end(key)
            return entry[1]

    def remember(self, key, message_id):
        with self._lock:
            self._entries[key] = (self._clock() + self._ttl, message_id)
            self._entries.move_to_end(key)
            while len(self._entries) > self._capacity:
                self._entries.popitem(last=False)

    def discard(self, key, message_id):
        with self._lock:
            entry = self._entries.get(key)
            if entry and entry[1] == message_id:
                self._entries.pop(key)

    def lookup(self, db, key, assistant_id, user_id, evidence_ids):
        message_id = self.get(key)
        if not message_id:
            return None
        message = saved_answer(db, message_id, assistant_id, user_id, evidence_ids)
        if message is None:
            self.discard(key, message_id)
        return message


def saved_answer(db, message_id, assistant_id, user_id, evidence_ids):
    message = db.scalar(
        select(Message)
        .join(Conversation)
        .outerjoin(AnswerFeedback, AnswerFeedback.message_id == Message.id)
        .where(
            Message.id == message_id,
            Message.role == "assistant",
            Conversation.assistant_id == assistant_id,
            Conversation.user_id == user_id,
            AnswerFeedback.helpful.is_not(False),
        )
    )
    if message is None or json.loads(message.citation_ids) != evidence_ids:
        return None
    return message
