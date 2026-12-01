"""Common trace format for all backends."""

import time


class Trace:
    """Collects the events of a run in the order they happen.

    Event types: thinking, text, tool_call, tool_result, error.
    `step` counts the model responses (one response can contain several tool calls).
    """

    def __init__(self):
        self.start = time.monotonic()
        self.events = []
        self.step = 0
        self.usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0}
        self.cost_usd = None
        self.error = None

    def add(self, type_, **fields):
        self.events.append({"t": round(time.monotonic() - self.start, 2), "step": self.step, "type": type_, **fields})

    def duration(self):
        return round(time.monotonic() - self.start, 2)
