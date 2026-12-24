"""Connection, handshake, Sleep wake-up, $I/$$ reading, and $13 unit-probe mixin for MachineController."""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

from inkcraft.gcode.compiler import pen_up_commands
from inkcraft.grbl.controller_types import (
    RESET_ANSWER_S,
    JobState,
    MachineProfile,
    MachineState,
    MachineStateError,
    Vec3,
)
from inkcraft.grbl.parser import parse_build_info
from inkcraft.grbl.streamer import CharacterCountingStreamer
from inkcraft.grbl.transport import list_serial_ports
from inkcraft.machine.calibration import STEP_KEYS
from inkcraft.machine.grbl_settings import (
    check_settings,
    infer_report_scale_from_probe,
    parse_g92_offset,
    parse_settings,
    report_scale,
)
from inkcraft.machine.ports import annotate_ports, is_auto_port, pick_serial_port

logger = logging.getLogger(__name__)


class _ControllerConnectMixin:
    """Port discovery, GRBL handshake/reconnect, firmware info/settings probing, and teardown."""

    @staticmethod
    def list_ports() -> list[dict[str, Any]]:
        return annotate_ports(list_serial_ports())

    @staticmethod
    def resolve_port(port: str | None, mock: bool) -> str:
        """Resolve ``"auto"`` to the best USB-serial device (COM numbers are not stable)."""
        if mock or (port or "").upper() == "MOCK":
            return "MOCK"
        if not is_auto_port(port):
            return str(port)
        found = pick_serial_port(list_serial_ports())
        if found is None:
            raise RuntimeError("未检测到写字机串口：请确认 USB 线已连接且已安装 CH340 驱动")
        return found

    @property
    def grbl_settings(self) -> dict[int, float]:
        with self._state_lock:
            return dict(self._grbl_settings)

    @property
    def report_inches(self) -> bool:
        with self._state_lock:
            return self._report_scale != 1.0

    @property
    def grbl_version(self) -> str:
        with self._state_lock:
            return self._grbl_version

    def _is_legacy_grbl(self) -> bool:
        """GRBL < 1.1 (e.g. 0.9j): forced by profile or detected from the banner."""
        if self._profile.legacy_grbl:
            return True
        ver = self._grbl_version
        if not ver:
            return False
        try:
            major, minor = ver.split(".", 1)
            return (int(major), int("".join(ch for ch in minor if ch.isdigit()) or 0)) < (1, 1)
        except ValueError:
            return False

    def _read_build_info(self) -> None:
        """Query ``$I`` so version & buffer sizes are populated even without a DTR boot banner."""
        try:
            lines = self._send_sync_lines(["$I"], timeout=1.5, capture=True)
        except Exception as exc:
            logger.debug("Reading GRBL $I build info skipped: %s", exc)
            return
        ver, planner, rx_buf, _ = parse_build_info(lines)
        with self._state_lock:
            if ver and not self._grbl_version:
                self._grbl_version = ver
            if planner is not None:
                self._buf_planner = planner
                self._planner_capacity = planner
            if rx_buf is not None:
                self._buf_rx = rx_buf
                if (
                    self._profile.stream_mode == "char_count"
                    and rx_buf > self._profile.rx_buffer
                    and not self._streaming_active
                ):
                    # 32-bit GRBL boards (e.g. 512B RX) benefit from a larger in-flight window
                    # so GRBL's 15-block lookahead planner never starves on dense curve segments.
                    eff_buf = min(rx_buf, max(self._profile.rx_buffer, 256))
                    self._streamer = CharacterCountingStreamer(rx_buffer=eff_buf)

    def _detect_report_scale(self, settings: dict[int, float]) -> float:
        """Determine actual status coordinate scale, verifying ``$13=1`` with a zero-motion probe.

        Some vendor GRBL 1.1f builds (notably Kuixiang) ship with ``$13=1`` yet continue
        reporting status coordinates in millimetres.  When idle, ``G21`` + ``G92 X25.4`` + ``?``
        (followed by immediate restore) distinguishes true inch reporting (1.0) from mm (25.4)
        without moving any stepper motor.
        """
        if int(settings.get(13, 0)) != 1:
            with self._state_lock:
                self._report_scale_pending = False
            return 1.0

        fallback = 1.0 if 35 in settings else report_scale(settings)
        with self._state_lock:
            is_idle = self._grbl_state == "Idle"
        if not is_idle:
            with self._state_lock:
                self._report_scale_pending = True
            return fallback

        try:
            offset_lines = self._send_sync_lines(["$#"], timeout=1.5, capture=True)
            orig_g92 = parse_g92_offset(offset_lines)
            self._query_status_sync(timeout=0.5)
            with self._state_lock:
                orig_raw_wpos_x = self._raw_wpos.x

            self._send_sync_lines(["G21", "G92 X25.4"], timeout=2.0)
            self._wait_grbl_idle(timeout=1.0)
            self._query_status_sync(timeout=0.5)
            with self._state_lock:
                probe_raw_x = self._raw_wpos.x

            detected = infer_report_scale_from_probe(probe_raw_x)
            scale = detected if detected is not None else fallback

            was_zero_g92 = orig_g92 is not None and all(abs(v) < 1e-4 for v in orig_g92)
            if was_zero_g92:
                self._send_sync_lines(["G92.1"], timeout=1.5)
            else:
                orig_x_mm = orig_raw_wpos_x * scale
                self._send_sync_lines([f"G92 X{orig_x_mm:.4f}"], timeout=1.5)
            self._wait_grbl_idle(timeout=1.0)
            with self._state_lock:
                self._report_scale_pending = False
            return scale
        except Exception as exc:
            logger.warning("Zero-motion $13 unit probe failed, using fallback (%s): %s", fallback, exc)
            return fallback

    def _read_grbl_settings(self, profile: MachineProfile) -> None:
        """Read ``$$`` once after connecting: actual report-unit verification + compatibility checks."""
        lines: list[str] = []
        last_exc: Exception | None = None
        for _ in range(2):
            try:
                lines = self._send_sync_lines(["$$"], timeout=3.0, capture=True)
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc
                time.sleep(0.1)
        if last_exc is not None:
            logger.warning("Reading GRBL $$ settings failed: %s", last_exc)
            return
        settings = parse_settings(lines)
        scale = self._detect_report_scale(settings)
        with self._state_lock:
            before = self._grbl_settings
            self._grbl_settings = settings
            self._report_scale = scale
        if any(k in before and before[k] != settings.get(k) for k in STEP_KEYS):
            self._steps_changed()
        self._query_status_sync(timeout=0.5)
        for warn in check_settings(profile, settings):
            self._bus.publish("alarm", warn)

    def write_grbl_settings(
        self, values: dict[str, float], *, profile: MachineProfile | None = None
    ) -> dict[str, Any]:
        """Write firmware ``$N=value`` parameters (EEPROM), then re-read ``$$``.

        ``profile`` checks the result against another profile than the active one.
        """
        cmds: list[str] = []
        for key, val in values.items():
            k = str(key).strip().lstrip("$")
            if not k.isdigit():
                raise ValueError(f"非法 GRBL 参数名: {key!r}")
            v = float(val)
            text = str(int(v)) if v.is_integer() else f"{v:.6f}".rstrip("0").rstrip(".")
            cmds.append(f"${int(k)}={text}")
        if not cmds:
            return {"written": [], "settings": {}}
        with self._op_lock:
            prof = self._require_idle_connected("写入固件参数")
            self._send_sync_lines(cmds, timeout=3.0)
            self._read_grbl_settings(profile or prof)
        return {
            "written": cmds,
            "settings": {f"${k}": v for k, v in sorted(self.grbl_settings.items())},
        }

    def connect(
        self,
        port: str,
        baud: int,
        profile: MachineProfile,
        mock: bool = True,
    ) -> dict[str, Any]:
        port = self.resolve_port(port, bool(mock))
        with self._op_lock:
            if self.is_busy_with_job():
                raise MachineStateError("有作业正在进行，请先中止作业再重新连接")
            self._shutdown_transport()
            self._set_work_zero("unknown", "重新连接了写字机")

            with self._state_lock:
                self._adopt_profile(profile)
                self._port = port
                self._baud = int(baud)
                self._mock = bool(mock or port.upper() == "MOCK")
                self._machine_state = MachineState.CONNECTING
                self._framing_return_state = MachineState.IDLE
                self._job_state = None
                self._job = None
                self._alarm_code = None
                self._attention = None
                self._grbl_settings = {}
                self._report_scale = 1.0
                self._report_scale_pending = False
                self._lost_z_offset = None
                self._reset_required = False
                self._work_zero = "unknown"
                self._size_drawing = None
                self._pen_drawing = None
                self._nib_drawing = None
                self._brush_drawing = None
                self._mpos = Vec3()
                self._wpos = Vec3()
                self._wco = Vec3()
                self._raw_mpos = Vec3()
                self._raw_wpos = Vec3()
                self._raw_wco = Vec3()
                self._streamer = CharacterCountingStreamer(
                    rx_buffer=profile.rx_buffer,
                    max_lines=1 if profile.stream_mode == "line" else None,
                )
                self._grbl_version = ""
                self._buf_rx = profile.rx_buffer
                self._estop_event.clear()
                self._pause_event.clear()
                self._abort_event.clear()
                welcome_before = self._welcome_count
                status_before = self._status_count

            self._publish_status()

            transport = self._create_transport(port, baud, profile)
            transport.set_callbacks(
                on_line=self._handle_rx_line,
                on_log=self._handle_serial_log,
                on_disconnect=self._handle_disconnect,
            )

            try:
                transport.open()
            except Exception as exc:
                with self._state_lock:
                    self._machine_state = MachineState.ERROR
                    self._transport = None
                self._publish_status()
                self._bus.publish(
                    "alarm",
                    {
                        "code": "SERIAL_OPEN_FAILED",
                        "message": f"串口打开失败 ({port}): {exc}",
                        "severity": "critical",
                    },
                )
                raise RuntimeError(f"Failed to open serial port {port}: {exc}") from exc

            self._transport = transport

            deadline = time.monotonic() + 3.5
            next_probe = 0.0
            with self._rx_cond:
                while (
                    self._welcome_count == welcome_before
                    and self._status_count == status_before
                    and time.monotonic() < deadline
                ):
                    now = time.monotonic()
                    if now >= next_probe:
                        transport.send_realtime(b"?")
                        next_probe = now + 0.25
                    self._rx_cond.wait(timeout=0.05)

            if self._welcome_count == welcome_before and self._status_count == status_before:
                self._shutdown_transport()
                with self._state_lock:
                    self._machine_state = MachineState.ERROR
                self._publish_status()
                raise TimeoutError(f"GRBL handshake timeout on {port}")

            if self._status_count == status_before:
                self._query_status_sync(timeout=0.6)

            # Boards that do not auto-reset on DTR remain in Sleep after `$SLP` across reconnects.
            if self._grbl_state == "Sleep":
                with self._state_lock:
                    wb = self._welcome_count
                transport.send_realtime(b"\x18")
                wake_dl = time.monotonic() + 1.2
                with self._rx_cond:
                    while self._welcome_count == wb and time.monotonic() < wake_dl:
                        self._rx_cond.wait(timeout=0.05)
                self._query_status_sync(timeout=0.5)
                if self._grbl_state == "Alarm":
                    try:
                        self._send_sync_lines(["$X"], timeout=1.5)
                        self._query_status_sync(timeout=0.5)
                    except Exception as exc:
                        logger.warning("Failed to unlock after waking from Sleep: %s", exc)

            self._read_build_info()
            self._read_grbl_settings(profile)
            self._query_status_sync(timeout=0.5)
            with self._state_lock:
                # Opening the port reboots many boards, and some greet more than once.
                self._expect_reset_until = time.monotonic() + RESET_ANSWER_S
                if self._estop_event.is_set():
                    self._machine_state = MachineState.ESTOPPED
                elif self._machine_state == MachineState.CONNECTING:
                    self._machine_state = (
                        MachineState.ALARM if self._grbl_state == "Alarm" else MachineState.IDLE
                    )

            if self.machine_state == MachineState.IDLE:
                try:
                    self._send_sync_lines(pen_up_commands(profile), timeout=2.0)
                    with self._state_lock:
                        self._pen_state = "up"
                except Exception as exc:
                    logger.warning("Initial pen-up command on connect failed: %s", exc)

            self._stop_poll.clear()
            self._poll_thread = threading.Thread(
                target=self._poll_loop, name="grbl-status-poll", daemon=True
            )
            self._poll_thread.start()
            self._publish_status()

            return {
                "machine_state": self.machine_state.value,
                "profile_id": profile.profile_id,
                "mock": self._mock,
                "port": port,
                "grbl_settings": {f"${k}": v for k, v in sorted(self._grbl_settings.items())},
            }

    def disconnect(self) -> dict[str, Any]:
        with self._op_lock:
            with self._state_lock:
                breakpoint_ = self._snapshot_breakpoint()
                in_motion = self._machine_state in (
                    MachineState.RUNNING,
                    MachineState.HOLDING,
                    MachineState.FRAMING,
                )
                self._abort_event.set()
            if in_motion:
                # GRBL would go on drawing its queue after the port closes, then rest with the pen down.
                try:
                    self._halt_motion(self._profile)
                except Exception as exc:
                    logger.warning("Stopping before disconnect failed: %s", exc)
            self._shutdown_transport()
            self._save_breakpoint(breakpoint_)
            with self._state_lock:
                self._machine_state = MachineState.DISCONNECTED
                if self._job is not None and self._job_state not in (
                    JobState.COMPLETED,
                    JobState.ABORTED,
                    JobState.FAILED,
                ):
                    self._job_state = JobState.ABORTED
                    if self._db is not None:
                        self._db.update_job(
                            self._job.job_id,
                            state=JobState.ABORTED.value,
                            error_message="Disconnected",
                        )
                self._job = None
                self._job_state = None
                self._alarm_code = None
                self._attention = None
            self._set_work_zero("unknown", "连接已断开")
            self._publish_status()
            return {"machine_state": MachineState.DISCONNECTED.value}

    def _shutdown_transport(self) -> None:
        self._stop_poll.set()
        self._poll_wake.set()
        if self._worker_thread is not None and self._worker_thread.is_alive():
            self._abort_event.set()
            with self._rx_cond:
                self._rx_cond.notify_all()
            self._worker_thread.join(timeout=1.5)
        self._worker_thread = None

        if self._poll_thread is not None and self._poll_thread.is_alive():
            self._poll_thread.join(timeout=1.0)
        self._poll_thread = None

        if self._transport is not None:
            try:
                self._transport.close()
            except Exception as exc:
                logger.debug("Transport close error ignored during shutdown: %s", exc)
            self._transport = None
