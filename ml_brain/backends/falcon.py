"""Run pinned Falcon weights in a disposable, deadline-bound local process."""

from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass
import json
from math import isfinite
from queue import Empty, Queue
import subprocess
import sys
from threading import Lock, Thread
from time import monotonic
from typing import Self

from .base import BackendIdentity, ModelReply, ModelRequest

FALCON_MODEL = "tiiuae/falcon-7b-instruct"
FALCON_REVISION = "8782b5c5d8c9290412416618f36a133653e85285"
_MAX_WORKER_REPLY_BYTES = 256 * 1024
_DEVICES = ("cpu", "cuda")
_DTYPES = ("bfloat16", "float16", "float32")


@dataclass(frozen=True)
class FalconMeasurement:
    inference_s: float
    peak_rss_bytes: int
    peak_cuda_reserved_bytes: int | None


class FalconBackend:
    """Keep one model process warm until it fails, exceeds a deadline, or closes."""

    def __init__(
        self,
        *,
        device: str = "cpu",
        dtype: str = "bfloat16",
        max_new_tokens: int = 512,
        local_files_only: bool = True,
        worker_command: Sequence[str] | None = None,
    ) -> None:
        """Validate inference settings and prepare the command for a lazily started Falcon worker."""
        if device not in _DEVICES or dtype not in _DTYPES:
            raise ValueError("unsupported Falcon device or dtype")
        if type(max_new_tokens) is not int or max_new_tokens <= 0:
            raise ValueError("max_new_tokens must be a positive integer")
        self._settings = {
            "runtime": "transformers", "device": device, "dtype": dtype,
            "max_new_tokens": max_new_tokens, "local_files_only": local_files_only,
            "decoding": "greedy",
        }
        self._command = tuple(worker_command) if worker_command is not None else (
            sys.executable, "-m", "ml_brain.backends._falcon_worker", device, dtype,
            str(max_new_tokens), "local" if local_files_only else "download",
        )
        if not self._command:
            raise ValueError("worker_command must be nonempty")
        self._lock = Lock()
        self._process: subprocess.Popen[bytes] | None = None
        self._closed = False
        self._last_measurement: FalconMeasurement | None = None

    def __enter__(self) -> Self:
        """Return the backend for use in a context that closes it on exit."""
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        """Close the backend when the context exits."""
        self.close()

    @property
    def last_measurement(self) -> FalconMeasurement | None:
        """Return the latest successful inference time and peak CPU and CUDA memory, when available."""
        return self._last_measurement

    def identity(self) -> BackendIdentity:
        """Return the pinned Falcon model and revision along with a copy of the inference settings."""
        return BackendIdentity("falcon", FALCON_MODEL, FALCON_REVISION, dict(self._settings))

    def close(self) -> None:
        """Mark the backend closed and stop the worker while holding the generation lock."""
        with self._lock:
            self._closed = True
            self._stop_worker()

    def _stop_worker(self) -> None:
        """Kill and reap the current worker, then close its pipes."""
        process, self._process = self._process, None
        if process is not None:
            process.kill()
            process.wait()
            assert process.stdin is not None and process.stdout is not None
            for pipe in (process.stdin, process.stdout):
                with suppress(OSError):
                    pipe.close()

    def _worker(self) -> subprocess.Popen[bytes]:
        """Reuse the active worker or start a fresh process with piped input and output."""
        if self._process is not None and self._process.poll() is not None:
            self._stop_worker()
        if self._process is None:
            self._process = subprocess.Popen(
                self._command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        return self._process

    def generate(self, request: ModelRequest, deadline: float) -> ModelReply:
        """Acquire the generation lock within the deadline and submit the request when the backend is open."""
        started = monotonic()
        if not isfinite(deadline):
            raise ValueError("Falcon requires a finite monotonic deadline")
        if started >= deadline or not self._lock.acquire(timeout=deadline - started):
            return ModelReply("", "timeout", elapsed_s=monotonic() - started)
        try:
            self._last_measurement = None
            if self._closed:
                return ModelReply("", "error", elapsed_s=monotonic() - started)
            return self._generate(request, deadline, started)
        finally:
            self._lock.release()

    def _generate(self, request: ModelRequest, deadline: float, started: float) -> ModelReply:
        """Exchange one request with the worker, recording valid measurements and stopping on failure."""
        try:
            payload = (json.dumps({
                "prompt": request.prompt, "role": request.role, "prompt_version": request.prompt_version,
            }, separators=(",", ":"), ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
            if monotonic() >= deadline:
                raise TimeoutError
            process = self._worker()
            result = self._exchange(process, payload, deadline)
            reply, measurement = _decode_reply(result, monotonic() - started)
            if monotonic() >= deadline:
                raise TimeoutError
        except TimeoutError:
            self._stop_worker()
            return ModelReply("", "timeout", elapsed_s=monotonic() - started)
        except (OSError, ValueError, OverflowError, RecursionError):
            self._stop_worker()
            return ModelReply("", "error", elapsed_s=monotonic() - started)

        if reply.status != "ok":
            self._stop_worker()
        self._last_measurement = measurement
        return reply

    @staticmethod
    def _exchange(process: subprocess.Popen[bytes], payload: bytes, deadline: float) -> bytes:
        """Send one request and wait for a bounded worker reply until the monotonic deadline."""
        stdin, stdout = process.stdin, process.stdout
        assert stdin is not None and stdout is not None
        replies: Queue[bytes | OSError] = Queue(maxsize=1)

        def transfer() -> None:
            """Transfer a request through the pipes and report the resulting bytes or I/O error."""
            try:
                stdin.write(payload)
                stdin.flush()
                replies.put(stdout.readline(_MAX_WORKER_REPLY_BYTES + 1))
            except OSError as error:
                replies.put(error)

        Thread(target=transfer, daemon=True).start()
        try:
            outcome = replies.get(timeout=max(0, deadline - monotonic()))
        except Empty:
            raise TimeoutError from None
        if isinstance(outcome, OSError):
            raise outcome
        return outcome


def _decode_reply(payload: bytes, elapsed_s: float) -> tuple[ModelReply, FalconMeasurement | None]:
    """Validate a worker reply and separate its model output from inference and memory measurements."""
    if len(payload) > _MAX_WORKER_REPLY_BYTES or not payload.endswith(b"\n"):
        raise ValueError("expected one complete Falcon worker reply")
    reply = json.loads(payload.decode("utf-8"))
    if reply == {"status": "error"}:
        return ModelReply("", "error", elapsed_s=elapsed_s), None
    if not isinstance(reply, dict) or reply.keys() != {
        "status", "text", "input_tokens", "output_tokens", "inference_s",
        "peak_rss_bytes", "peak_cuda_reserved_bytes",
    } or reply["status"] != "ok" or not isinstance(reply["text"], str):
        raise ValueError("malformed Falcon worker reply")

    def uint(value: object) -> int:
        """Accept only nonnegative integer values for token counts and memory measurements."""
        if type(value) is not int or value < 0:
            raise ValueError("invalid Falcon worker measurement")
        return value

    inference_s = reply["inference_s"]
    if type(inference_s) not in (int, float) or not isfinite(inference_s) or inference_s < 0:
        raise ValueError("invalid Falcon inference duration")
    cuda_bytes = reply["peak_cuda_reserved_bytes"]
    return (
        ModelReply(
            reply["text"], elapsed_s=elapsed_s, input_tokens=uint(reply["input_tokens"]),
            output_tokens=uint(reply["output_tokens"]), model=FALCON_MODEL,
        ),
        FalconMeasurement(
            float(inference_s), uint(reply["peak_rss_bytes"]),
            uint(cuda_bytes) if cuda_bytes is not None else None,
        ),
    )
