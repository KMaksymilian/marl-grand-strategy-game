"""Exercise the real HTTP parser with local, scripted socket streams."""

from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Event
from time import monotonic
import unittest
from unittest.mock import Mock, patch

from ml_brain.backends.jev_transport import JevTransport, MAX_RESPONSE_BYTES


_OK = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}"


class JevTransportTests(unittest.TestCase):
    def setUp(self):
        self.sockets = []
        self.responses = iter([_OK, _OK])

        def connect(connection):
            sock = connection.sock = Mock()
            sock.makefile.side_effect = lambda *args: BytesIO(next(self.responses))
            self.sockets.append(sock)

        self.enterContext(patch("ml_brain.backends.jev_transport.HTTPSConnection.connect", connect))
        self.pool = JevTransport(max_connections=1)
        self.addCleanup(self.pool.close)

    def test_reuse_and_close(self):
        for key in ("first", "second"):
            self.assertEqual(self.pool(b"{}", key, monotonic() + 2), b"{}")
        sock, = self.sockets
        headers = [call.args[0] for call in sock.sendall.call_args_list if call.args[0].startswith(b"POST")]
        self.assertEqual(len(headers), 2)
        self.assertIn(b"Bearer second", headers[1])
        self.assertNotIn(b"first", headers[1])
        sock.close.assert_not_called()
        self.pool.close()
        sock.close.assert_called_once()
        with self.assertRaises(RuntimeError):
            self.pool(b"{}", "key", monotonic() + 2)

    def test_no_reuse_when_disabled_or_peer_closes(self):
        self.responses = iter([_OK.replace(b"200 OK", b"200 OK\r\nConnection: close"), _OK, _OK, _OK])
        control = JevTransport(keep_alive=False)
        self.addCleanup(control.close)
        for transport in (self.pool, self.pool, control, control):
            self.assertEqual(transport(b"{}", "key", monotonic() + 2), b"{}")
        self.assertEqual(len(self.sockets), 4)
        self.sockets[-1].close.assert_called_once()

    def test_failures_discard_connection_without_retry(self):
        self.responses = iter([
            _OK.replace(b"200 OK", b"429 Limited"),
            _OK[:-1],
            b"HTTP/1.1 200 OK\r\n\r\n" + b"x" * (MAX_RESPONSE_BYTES + 1),
            b"",
            _OK,
        ])
        for count in range(1, 5):
            with self.assertRaises(OSError):
                self.pool(b"{}", "key", monotonic() + 2)
            self.assertEqual(len(self.sockets), count)
            self.sockets[-1].close.assert_called_once()
        self.assertEqual(self.pool(b"{}", "key", monotonic() + 2), b"{}")

    def test_expired_decision_never_connects(self):
        with self.assertRaises(TimeoutError):
            self.pool(b"{}", "key", monotonic() - 1)
        self.assertFalse(self.sockets)

    def test_bad_key_is_not_echoed(self):
        with self.assertRaises(ValueError) as error:
            self.pool(b"{}", "secret\r\nheader", monotonic() + 2)
        self.assertNotIn("secret", str(error.exception))
        self.assertFalse(self.sockets)

    def test_expired_after_connect_never_sends(self):
        with patch("ml_brain.backends.jev_transport.monotonic", side_effect=[1, 2, 4]):
            with self.assertRaises(TimeoutError):
                self.pool(b"{}", "key", 3)
        sock, = self.sockets
        sock.sendall.assert_not_called()
        sock.close.assert_called_once()

    def test_wait_counts_against_deadline_and_close_retires_busy_socket(self):
        entered, release = Event(), Event()

        def blocking_response():
            entered.set()
            release.wait(5)
            yield _OK

        self.responses = blocking_response()
        with ThreadPoolExecutor(max_workers=1) as executor:
            active = executor.submit(self.pool, b"{}", "key", monotonic() + 5)
            try:
                self.assertTrue(entered.wait(2))
                with self.assertRaises(TimeoutError):
                    self.pool(b"{}", "key", monotonic() + 0.02)
                self.assertEqual(len(self.sockets), 1)
                self.pool.close()
                self.sockets[0].close.assert_not_called()
            finally:
                release.set()
            self.assertEqual(active.result(), b"{}")
            self.sockets[0].close.assert_called_once()
