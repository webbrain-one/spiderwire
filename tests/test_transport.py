"""Tests for RS485Transport — focused on auto-reconnect under the
USB-RS485 wedge scenarios that previously required `ha core restart`
(see logs cited in the v0.1.0 → unreleased fix)."""

from __future__ import annotations

from unittest.mock import patch

import pytest
import serial

from spiderwire.protocol import (
    ModbusTimeoutError,
    append_crc,
)
from spiderwire.transport import RS485Transport


class _FakeSerial:
    """Minimal stand-in for ``serial.Serial`` used by RS485Transport.

    Each instance tracks a queue of reads (bytes or exceptions) and a
    flag for whether ``reset_input_buffer`` should raise — both useful
    for simulating a wedged FD without a real port.
    """

    def __init__(self, **kwargs):
        self.is_open = True
        self.in_waiting = 0
        self.kwargs = kwargs
        self.read_queue: list[bytes | Exception] = []
        self.writes: list[bytes] = []
        self.reset_error: Exception | None = None
        self.flush_error: Exception | None = None
        self.closed_count = 0

    def read(self, n: int) -> bytes:
        if not self.read_queue:
            return b""
        item = self.read_queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def write(self, data: bytes) -> int:
        self.writes.append(bytes(data))
        return len(data)

    def flush(self) -> None:
        if self.flush_error is not None:
            raise self.flush_error

    def reset_input_buffer(self) -> None:
        if self.reset_error is not None:
            raise self.reset_error

    def close(self) -> None:
        self.closed_count += 1
        self.is_open = False


@pytest.fixture
def fake_serial_factory(monkeypatch):
    """Replace ``serial.Serial`` with a factory that records each
    instance it produces, so tests can drive their reads/errors and
    assert on reopen behavior."""
    instances: list[_FakeSerial] = []

    def _factory(**kwargs):
        s = _FakeSerial(**kwargs)
        instances.append(s)
        return s

    monkeypatch.setattr(serial, "Serial", _factory)
    return instances


def _ok_read_response(addr: int = 0x0A, qty: int = 1) -> bytes:
    """A valid FC03 response frame with `qty` zero-valued registers."""
    import struct

    payload = struct.pack(">BBB", addr, 0x03, qty * 2) + b"\x00\x00" * qty
    return append_crc(payload)


class TestInvalidationOnRead:
    def test_serialexception_on_read_invalidates_and_raises_timeout(
        self, fake_serial_factory
    ):
        tx = RS485Transport("/dev/null-fake", reopen_cooldown=0.0)
        ser = fake_serial_factory[0]
        ser.read_queue = [
            serial.SerialException(
                "device reports readiness to read but returned no data"
            )
        ]

        with pytest.raises(ModbusTimeoutError):
            tx.read_holding_registers(0x0A, 0, 1)

        assert tx._port_dead is True
        # Old FD should have been closed eagerly so the next op reopens.
        assert ser.closed_count >= 1

    def test_oserror_on_send_invalidates(self, fake_serial_factory):
        tx = RS485Transport("/dev/null-fake", reopen_cooldown=0.0)
        ser = fake_serial_factory[0]
        # termios.error is an OSError subclass — same fingerprint as the
        # production crash on a wedged USB adapter.
        ser.reset_error = OSError(5, "I/O error")

        with pytest.raises(ModbusTimeoutError):
            tx.read_holding_registers(0x0A, 0, 1)

        assert tx._port_dead is True


class TestReopenOnNextCall:
    def test_next_op_reopens_and_succeeds(self, fake_serial_factory):
        tx = RS485Transport("/dev/null-fake", reopen_cooldown=0.0)
        ser1 = fake_serial_factory[0]
        ser1.read_queue = [serial.SerialException("wedged")]
        with pytest.raises(ModbusTimeoutError):
            tx.read_holding_registers(0x0A, 0, 1)

        # Next op should construct a fresh _FakeSerial and use it.
        # Provide a 3-byte head + tail so _transact succeeds.
        # FC03 with qty=1 → total = 5 + 2 = 7 bytes; head = first 3.
        good = _ok_read_response(addr=0x0A, qty=1)
        # Pre-load it onto whatever the *next* serial instance will be
        # by hooking the factory to seed reads on creation.
        original_factory = serial.Serial

        def seeded_factory(**kwargs):
            s = original_factory(**kwargs)
            s.read_queue = [good[:3], good[3:]]
            return s

        with patch.object(serial, "Serial", seeded_factory):
            resp = tx.read_holding_registers(0x0A, 0, 1)

        assert resp.addr == 0x0A
        assert tx._port_dead is False
        # A new serial instance was created on top of the original.
        assert len(fake_serial_factory) == 2

    def test_reopen_failure_keeps_port_dead_with_backoff(
        self, fake_serial_factory
    ):
        tx = RS485Transport("/dev/null-fake", reopen_cooldown=10.0)
        ser1 = fake_serial_factory[0]
        ser1.read_queue = [serial.SerialException("wedged")]
        with pytest.raises(ModbusTimeoutError):
            tx.read_holding_registers(0x0A, 0, 1)
        assert tx._port_dead is True

        # Cooldown not elapsed: next op should not even attempt to open.
        opens_before = len(fake_serial_factory)
        with pytest.raises(ModbusTimeoutError, match="reopen pending"):
            tx.read_holding_registers(0x0A, 0, 1)
        assert len(fake_serial_factory) == opens_before

        # Cooldown elapsed but the port is still gone (open() raises):
        # we should attempt once, fail with ModbusTimeoutError, then
        # back off again.
        tx._next_reopen_attempt = 0.0

        def failing_open(**kwargs):
            raise serial.SerialException("device unplugged")

        with patch.object(serial, "Serial", failing_open):
            with pytest.raises(ModbusTimeoutError, match="reopen failed"):
                tx.read_holding_registers(0x0A, 0, 1)
        assert tx._port_dead is True


class TestBlindWriteWedgeRecovery:
    def test_drain_failure_on_blind_write_invalidates_but_does_not_raise(
        self, fake_serial_factory
    ):
        """A `wait_for_response=False` write whose post-write drain
        fails must not propagate — the write already went out and the
        caller didn't ask for a reply. The port still gets marked for
        reopen so the next op picks up cleanly."""
        tx = RS485Transport("/dev/null-fake", reopen_cooldown=0.0)
        ser = fake_serial_factory[0]
        ser.in_waiting = 1  # force the drain branch
        ser.reset_error = None  # initial _send must succeed

        # Flip the reset error on *after* _send completes — pyserial
        # checks reset_input_buffer twice on this path. Easiest way to
        # target the post-send drain only: flip after first call.
        original_reset = ser.reset_input_buffer
        calls = {"n": 0}

        def reset_then_fail():
            calls["n"] += 1
            if calls["n"] >= 2:
                raise OSError(5, "I/O error")
            return original_reset()

        ser.reset_input_buffer = reset_then_fail

        # Should return None without raising.
        result = tx.write_register(0x04, 10, 7, wait_for_response=False)
        assert result is None
        assert tx._port_dead is True
