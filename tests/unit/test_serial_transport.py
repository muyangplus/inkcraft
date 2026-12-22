"""PySerialTransport I/O loop against an in-memory serial port."""

from __future__ import annotations

import threading
import time
from typing import Callable

import pytest
import serial

from inkcraft.grbl.transport import PySerialTransport


class FakeSerial:
    def __init__(self, **_kw) -> None:
        self.is_open = True
        self.written: list[bytes] = []
        self.fail = False
        self._rx = bytearray()
        self._lock = threading.Lock()

    def feed(self, data: bytes) -> None:
        with self._lock:
            self._rx.extend(data)

    @property
    def in_waiting(self) -> int:
        if self.fail:
            raise serial.SerialException("device unplugged")
        with self._lock:
            return len(self._rx)

    def read(self, n: int = 1) -> bytes:
        with self._lock:
            chunk = bytes(self._rx[:n])
            del self._rx[:n]
        if not chunk:
            time.sleep(0.002)
        return chunk

    def write(self, data: bytes) -> int:
        self.written.append(bytes(data))
        return len(data)

    def flush(self) -> None:
        pass

    def close(self) -> None:
        self.is_open = False


def _wait(cond: Callable[[], bool], timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < deadline, "condition not reached in time"
        time.sleep(0.005)


@pytest.fixture
def port(monkeypatch: pytest.MonkeyPatch):
    fake = FakeSerial()
    monkeypatch.setattr(serial, "Serial", lambda **_kw: fake)
    transport = PySerialTransport("FAKE")
    yield transport, fake
    transport.close()


def test_lines_are_reassembled_and_commands_terminated(port) -> None:
    transport, fake = port
    lines: list[str] = []
    transport.set_callbacks(on_line=lines.append)
    transport.open()
    fake.feed(b"Grbl 1.1f ['$' for ")
    fake.feed(b"help]\r\n\r\nok\r\npart")
    _wait(lambda: len(lines) == 2)
    assert lines == ["Grbl 1.1f ['$' for help]", "ok"]

    transport.send_line("  G0 X1  ")
    transport.send_line("   ")
    transport.send_realtime(b"?")
    _wait(lambda: len(fake.written) == 2)
    assert sorted(fake.written) == [b"?", b"G0 X1\n"]


def test_soft_reset_discards_queued_lines_and_goes_first(port) -> None:
    transport, fake = port
    # Queue before the I/O thread starts so the ordering is deterministic.
    transport.send_line("G1 X10")
    transport.send_realtime(b"!")
    transport.send_realtime(b"\x18")
    transport.open()
    _wait(lambda: len(fake.written) >= 2)
    transport.close()
    assert fake.written == [b"\x18", b"!"]


def test_unplugged_device_reports_disconnect(port) -> None:
    transport, fake = port
    reasons: list[str] = []
    transport.set_callbacks(on_disconnect=reasons.append)
    transport.open()
    assert transport.is_open()
    fake.fail = True
    _wait(lambda: bool(reasons))
    assert reasons == ["device unplugged"]
    assert not transport.is_open()


def test_close_is_idempotent_and_silent(port) -> None:
    transport, fake = port
    reasons: list[str] = []
    transport.set_callbacks(on_disconnect=reasons.append)
    transport.open()
    transport.close()
    transport.close()
    assert not transport.is_open() and not fake.is_open and reasons == []
