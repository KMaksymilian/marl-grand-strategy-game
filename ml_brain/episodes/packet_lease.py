"""Protect mutable learner ownership across orchestrator daemon deadlines."""
from threading import Event, Lock
from weakref import WeakSet

from ..algorithms.td_falcon import TDFalcon


class UnsafeDecisionError(RuntimeError):
    """Discard this attempt and recover from the last completed checkpoint."""


_pending = WeakSet()
_guard = Lock()


def require_idle(model):
    with _guard:
        if isinstance(model, TDFalcon) and model in _pending:
            raise UnsafeDecisionError("decision worker still active")


class PacketLease:
    """Close before settlement, including when a scheduled daemon has not started yet."""

    def __init__(self):
        self.closed = False
        self.idle = Event()
        self.idle.set()

    def begin(self, model):
        with _guard:
            if self.closed:
                raise TimeoutError("packet closed")
            if isinstance(model, TDFalcon):
                if model in _pending:
                    raise UnsafeDecisionError("model already in use")
                _pending.add(model)
            self.idle.clear()

    def finish(self, model):
        with _guard:
            if isinstance(model, TDFalcon):
                _pending.remove(model)
            self.idle.set()

    def close(self, grace=1.0):
        with _guard:
            self.closed = True
        if not self.idle.wait(grace):
            raise UnsafeDecisionError("decision did not stop after timeout, discard attempt")
