"""Bounded TypeSafe HTTPS transport with one monotonic deadline per decision."""

from http.client import HTTPException, HTTPSConnection
from math import isfinite
from threading import Condition
from time import monotonic


MAX_RESPONSE_BYTES = 1024 * 1024


class JevHTTPError(OSError):
    """Keep the numeric status only. The reason and body may echo credentials."""

    def __init__(self, status: int):
        self.status = status
        super().__init__(f"TypeSafe HTTP request failed ({status})")


def _remaining(deadline: float) -> float:
    remaining = deadline - monotonic()
    if not isfinite(remaining) or remaining <= 0:
        raise TimeoutError("TypeSafe decision deadline elapsed")
    return remaining


class JevTransport:
    """Lease each connection exclusively. Never replay a possibly billed POST.

    The backend also bounds the calling worker's wait because DNS and blocking
    reads may outlive socket timeouts. A late worker still owns its pool slot.
    """

    def __init__(self, max_connections: int = 4, *, keep_alive: bool = True) -> None:
        if type(max_connections) is not int or max_connections < 1:
            raise ValueError("max_connections must be a positive integer")
        self._limit = max_connections
        self._keep_alive = keep_alive
        self._condition = Condition()
        self._active = 0
        self._idle: list[HTTPSConnection] = []
        self._closed = False

    def close(self) -> None:
        """Wake waiters and retire outstanding leases when their owners return."""
        with self._condition:
            self._closed = True
            idle, self._idle = self._idle, []
            self._condition.notify_all()
        for connection in idle:
            connection.close()

    def __call__(self, body: bytes, api_key: str, deadline: float) -> bytes:
        # http.client may include malformed header values in its exceptions.
        if not api_key or not api_key.isascii() or not api_key.isprintable():
            raise ValueError("Invalid TypeSafe API key")
        with self._condition:
            while not self._closed and self._active >= self._limit:
                self._condition.wait(_remaining(deadline))
            if self._closed:
                raise RuntimeError("TypeSafe transport closed")
            _remaining(deadline)
            self._active += 1
            connection = self._idle.pop() if self._idle else None

        reusable = False
        try:
            if connection is None:
                connection = HTTPSConnection("api.typesafe.ai", timeout=_remaining(deadline))
                connection.set_debuglevel(0)
                connection.connect()
            sock = connection.sock
            sock.settimeout(_remaining(deadline))
            connection.request("POST", "/v1/systemone", body=body, headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Connection": "keep-alive" if self._keep_alive else "close",
            })
            sock.settimeout(_remaining(deadline))
            with connection.getresponse() as response:
                if response.status != 200:
                    raise JevHTTPError(response.status)
                data = bytearray()
                while True:
                    sock.settimeout(_remaining(deadline))
                    chunk = response.read1(min(65536, MAX_RESPONSE_BYTES + 1 - len(data)))
                    if not chunk:
                        if response.length:
                            raise OSError("Truncated TypeSafe response")
                        break
                    data.extend(chunk)
                    if len(data) > MAX_RESPONSE_BYTES:
                        raise OSError("TypeSafe response exceeds the size limit")
            _remaining(deadline)
            reusable = self._keep_alive and not response.will_close and connection.sock is not None
            return bytes(data)
        except HTTPException:
            raise OSError("Invalid TypeSafe HTTP response") from None
        finally:
            with self._condition:
                self._active -= 1
                self._condition.notify()
                if connection is not None:
                    if reusable and not self._closed:
                        self._idle.append(connection)
                    else:
                        connection.close()
