"""Task-local capture of authoritative provider usage, never prompt text."""

from contextvars import ContextVar
from dataclasses import dataclass

MAX_REPORTED_TOKENS = 10_000_000


@dataclass
class Capture:
    counts: tuple[int, int] | None = None


current: ContextVar[Capture | None] = ContextVar("generation_usage", default=None)


def valid_count(value):
    return type(value) is int and 0 <= value <= MAX_REPORTED_TOKENS


def report(input_tokens, output_tokens):
    capture = current.get()
    if capture is not None and valid_count(input_tokens) and valid_count(output_tokens):
        capture.counts = (input_tokens, output_tokens)


def cloud_usage(payload, *, claude=False):
    if not isinstance(payload, dict):
        return
    if claude:
        values = [
            payload.get("input_tokens"),
            payload.get("cache_creation_input_tokens", 0),
            payload.get("cache_read_input_tokens", 0),
        ]
        if all(valid_count(value) for value in values):
            report(sum(values), payload.get("output_tokens"))
    else:
        report(payload.get("prompt_tokens"), payload.get("completion_tokens"))


def local_usage(payload):
    if isinstance(payload, dict):
        report(payload.get("prompt_eval_count"), payload.get("eval_count"))
