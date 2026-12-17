"""Native 奎享-style GRBL control scheme: coordinates, pen modes, timing, streaming, firmware."""

from __future__ import annotations

import json
from pathlib import Path
import time

import numpy as np
import pytest

from inkcraft.api.schemas import (
    ComposedPage,
    MachineMacro,
    MachineProfile,
    MachineState,
    OptimizeConfig,
    PenConfig,
    StrokeItem,
    Vec2,
)
from inkcraft.core.db import Database
from inkcraft.core.events import EventBus
from inkcraft.docparse.service import decode_text_bytes
from inkcraft.gcode.compiler import compile_page_gcode, pen_down_commands, pen_up_commands, split_custom_gcode
from inkcraft.gcode.optimizer import optimize_page
from inkcraft.grbl.controller import MachineController
from inkcraft.grbl.mock import MockGrblTransport
from inkcraft.grbl.parser import parse_build_info, parse_grbl_line, parse_status_line
from inkcraft.grbl.streamer import CharacterCountingStreamer
from inkcraft.machine.geometry import (
    machine_bounds,
    machine_to_page,
    page_delta_to_machine,
    page_to_machine,
)
from inkcraft.machine.grbl_settings import check_settings, parse_settings, report_scale
from inkcraft.machine.ports import pick_serial_port

ROOT = Path(__file__).resolve().parents[2]


def _builtin(profile_id: str) -> MachineProfile:
    raw = json.loads((ROOT / "config" / "default_profiles.json").read_text(encoding="utf-8"))
    return MachineProfile(**next(p for p in raw if p["profile_id"] == profile_id))


def _page(*pts: float, w: float = 200.0, h: float = 280.0) -> ComposedPage:
    return ComposedPage(page_index=0, width_mm=w, height_mm=h, strokes=[StrokeItem(id=0, pts=list(pts))])


# ---------------------------------------------------------------------------
# Coordinate model
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("origin", ["top_left", "top_right", "bottom_left", "bottom_right"])
@pytest.mark.parametrize("x_axis", ["auto", "right", "left"])
@pytest.mark.parametrize("y_axis", ["auto", "down", "up"])
@pytest.mark.parametrize("swap", [False, True])
@pytest.mark.parametrize("rot", [0.0, 3.5])
def test_page_machine_roundtrip(origin: str, x_axis: str, y_axis: str, swap: bool, rot: float) -> None:
    prof = MachineProfile(
        origin=origin, x_axis=x_axis, y_axis=y_axis, swap_xy=swap, rotation_deg=rot,
        invert_x=True, offset_mm=Vec2(x=1.5, y=-2.0),
    )
    for x, y in ((0.0, 0.0), (12.3, 45.6), (175.0, 226.0)):
        mx, my = page_to_machine(x, y, 175.0, 226.0, prof)
        assert machine_to_page(mx, my, 175.0, 226.0, prof) == pytest.approx((x, y), abs=1e-9)


def test_legacy_profiles_unchanged() -> None:
    assert page_to_machine(10, 20, 210, 297, MachineProfile(origin="top_left")) == (10, 20)
    assert page_to_machine(10, 20, 210, 297, MachineProfile(origin="bottom_left")) == (10, 277)
    assert page_to_machine(10, 20, 210, 297, MachineProfile(origin="bottom_left", invert_y=True)) == (10, 20)
    assert page_to_machine(10, 20, 210, 297, MachineProfile(invert_x=True)) == (200, 20)


def test_rotation_about_page_centre() -> None:
    prof = MachineProfile(rotation_deg=90.0)
    cx, cy = page_to_machine(100.0, 140.0, 200.0, 280.0, prof)
    assert (cx, cy) == pytest.approx((100.0, 140.0))  # centre is fixed
    x, y = page_to_machine(110.0, 140.0, 200.0, 280.0, prof)
    assert (x, y) == pytest.approx((100.0, 150.0))  # clockwise on paper (y down)


def test_kx_left_up_frame() -> None:
    prof = _builtin("kx_grbl_stepper_z")
    # origin top-left, standard GRBL axes: writing down the page runs in -Y
    assert page_to_machine(30.0, 50.0, 175.0, 226.0, prof) == (30.0, -50.0)
    assert page_delta_to_machine(0.0, 1.0, prof) == (0.0, -1.0)  # jog ↓
    assert page_delta_to_machine(1.0, 0.0, prof) == (1.0, 0.0)  # jog →
    x0, y0, x1, y1 = machine_bounds(prof)
    assert (x0, x1) == (0.0, prof.workspace_mm.x)
    assert (y0, y1) == (-prof.workspace_mm.y, 0.0)


# ---------------------------------------------------------------------------
# Pen modes, timing and G-code
# ---------------------------------------------------------------------------


def test_kx_builtin_profile_uses_factory_defaults() -> None:
    prof = _builtin("kx_grbl_stepper_z")
    assert prof.port == "auto"
    assert (prof.pen.mode, prof.pen.z_up_mm, prof.pen.z_down_mm, prof.pen.z_feed) == ("z", 0.0, 4.5, 2200.0)
    assert (prof.pen.dwell_ms, prof.pen.down_delay_ms, prof.pen.up_delay_ms) == (0, 0, 0)
    assert (prof.feed_draw, prof.feed_travel, prof.jog_feed) == (2600.0, 6000.0, 4000.0)
    assert prof.auto_zero_on_start and not prof.sleep_after_job
    assert prof.grbl_expected == {}


def test_pen_delays_order() -> None:
    prof = MachineProfile(pen=PenConfig(mode="z", z_up_mm=0, z_down_mm=2, z_feed=3000, dwell_ms=50,
                                        down_delay_ms=200, up_delay_ms=300))
    assert pen_down_commands(prof) == ["G1 Z2 F3000", "G4 P0.25"]  # settle + after-touch pause
    assert pen_up_commands(prof) == ["G4 P0.3", "G0 Z0", "G4 P0.05"]  # pause before lift
    assert pen_up_commands(prof, include_dwell=False) == ["G0 Z0"]  # safety lifts never wait


def test_laser_mode_and_custom_gcode() -> None:
    prof = _builtin("kx_grbl_laser").model_copy(update={"start_gcode": "M8;g4 p0.1", "end_gcode": "M9"})
    g = compile_page_gcode(_page(10.0, 10.0, 20.0, 30.0), prof)
    assert "M3 S1000" in g.lines and g.lines.count("M5") >= 2
    assert "G0 X10 Y-10 F7500" in g.lines and "G1 X20 Y-30 F3600" in g.lines
    assert "M8" in g.lines and "G4 P0.1" in g.lines and "M9" in g.lines
    assert split_custom_gcode("M3 S0 (comment);\n\nG4 P1") == ["M3 S0", "G4 P1"]
    codes = [w["code"] for w in check_settings(prof, {32: 0.0})]
    assert "GRBL_LASER_MODE_OFF" in codes


def test_stepper_where_plus_z_lowers_the_pen() -> None:
    prof = _builtin("kx_grbl_stepper_z")
    g = compile_page_gcode(_page(5.0, 5.0, 6.0, 6.0), prof)
    assert g.lines.index("G1 Z4.5 F2200") > g.lines.index("G0 X5 Y-5 F6000")
    assert "G0 Z0" in g.lines


def test_min_time_optimizer_minimizes_writing_time_and_pen_lifts() -> None:
    prof = _builtin("kx_grbl_stepper_z")
    # Two rows of text strokes + a 4-edge box split into 4 separate non-reversible strokes
    strokes = [
        # Row 1 left-to-right
        StrokeItem(id=0, block_id="p0", kind="text", reversible=False, pts=[10.0, 10.0, 30.0, 10.0]),
        StrokeItem(id=1, block_id="p0", kind="text", reversible=False, pts=[150.0, 10.0, 170.0, 10.0]),
        # Row 2 left-to-right (huge 160mm carriage return if not reversed/reordered!)
        StrokeItem(id=2, block_id="p0", kind="text", reversible=False, pts=[10.0, 20.0, 30.0, 20.0]),
        StrokeItem(id=3, block_id="p0", kind="text", reversible=False, pts=[150.0, 20.0, 170.0, 20.0]),
        # 4 touching box edges in scrambled order -> min_time should chain them into 1 continuous stroke!
        StrokeItem(id=4, block_id="p1", kind="text", reversible=False, pts=[10.0, 30.0, 20.0, 30.0]),
        StrokeItem(id=5, block_id="p1", kind="text", reversible=False, pts=[20.0, 40.0, 10.0, 40.0]),
        StrokeItem(id=6, block_id="p1", kind="text", reversible=False, pts=[20.0, 30.0, 20.0, 40.0]),
        StrokeItem(id=7, block_id="p1", kind="text", reversible=False, pts=[10.0, 40.0, 10.0, 30.0]),
    ]
    raw_page = ComposedPage(page_index=0, width_mm=210.0, height_mm=297.0, strokes=strokes)
    opt_none = optimize_page(raw_page, OptimizeConfig(travel="none"), profile=prof)
    opt_min = optimize_page(raw_page, OptimizeConfig(travel="min_time"), profile=prof)

    assert OptimizeConfig().travel == "min_time"
    # 4 touching box edges merge into 1 stroke -> 8 strokes become 5 strokes!
    assert opt_min.stats.stroke_count < opt_none.stats.stroke_count
    assert opt_min.stats.stroke_count == 5
    # Eliminates the 160mm carriage return -> dramatically less travel & lower writing time
    assert opt_min.stats.travel_mm < opt_none.stats.travel_mm * 0.65
    assert opt_min.stats.est_s < opt_none.stats.est_s

    # Compiler also fuses exact-touching consecutive strokes without redundant pen lifts
    touching_page = ComposedPage(
        page_index=0,
        width_mm=210.0,
        height_mm=297.0,
        strokes=[
            StrokeItem(id=0, kind="text", pts=[10.0, 10.0, 20.0, 10.0]),
            StrokeItem(id=1, kind="text", pts=[20.0, 10.0, 20.0, 20.0]),
        ],
    )
    comp = compile_page_gcode(touching_page, prof)
    assert comp.lines.count("G1 Z4.5 F2200") == 1


def test_step_idle_drop_warning_on_stepper_z() -> None:
    slow_delay = _builtin("kx_grbl_stepper_z").model_copy(
        update={"pen": _builtin("kx_grbl_stepper_z").pen.model_copy(update={"down_delay_ms": 200})}
    )
    codes_warn = [w["code"] for w in check_settings(slow_delay, {1: 25.0})]
    assert "GRBL_STEP_IDLE_DROP" in codes_warn

    zero_delay = _builtin("kx_grbl_stepper_z")
    codes_info = [w["code"] for w in check_settings(zero_delay, {1: 25.0})]
    assert "GRBL_STEP_IDLE_DROP" not in codes_info
    assert "GRBL_STEP_IDLE_INFO" in codes_info

    # $1=255 (always energized) produces no idle-drop warning
    codes_locked = [w["code"] for w in check_settings(slow_delay, {1: 255.0})]
    assert "GRBL_STEP_IDLE_DROP" not in codes_locked
    assert "GRBL_STEP_IDLE_INFO" not in codes_locked


# ---------------------------------------------------------------------------
# Streaming, legacy GRBL, firmware settings, ports, text encoding
# ---------------------------------------------------------------------------


def test_line_by_line_streaming() -> None:
    s = CharacterCountingStreamer(rx_buffer=128, max_lines=1)
    assert s.can_send("G1 X1")
    s.on_sent(0, "G1 X1")
    assert not s.can_send("G1 X2")  # 单步: wait for ok
    s.on_ok()
    assert s.can_send("G1 X2")
    fast = CharacterCountingStreamer(rx_buffer=128)
    fast.on_sent(0, "G1 X1")
    assert fast.can_send("G1 X2")


def test_legacy_grbl09_status() -> None:
    st = parse_status_line("<Idle,MPos:1.000,-2.500,0.000,WPos:0.500,-2.500,0.000,Buf:0,RX:0>")
    assert st is not None and st.state == "Idle"
    assert st.mpos == (1.0, -2.5, 0.0) and st.wpos == (0.5, -2.5, 0.0)
    st11 = parse_status_line("<Run|MPos:1.000,2.000,3.000|FS:500,0>")
    assert st11 is not None and st11.mpos == (1.0, 2.0, 3.0) and st11.feed == 500.0


def test_grbl_settings_checks() -> None:
    s = parse_settings(["$13=1", "$32=1", "$100=80.000", "junk", "$101=150"])
    assert report_scale(s) == 25.4
    prof = MachineProfile(pen=PenConfig(mode="z"), grbl_expected={"$101": 160})
    codes = [w["code"] for w in check_settings(prof, s)]
    assert "GRBL_SETTING_MISMATCH" in codes
    assert "GRBL_LASER_MODE" not in codes  # harmless for a Z-stepper pen
    servo = MachineProfile(pen=PenConfig(mode="servo"))
    assert "GRBL_LASER_MODE" in [w["code"] for w in check_settings(servo, s)]


def test_pick_serial_port_prefers_ch340() -> None:
    ports = [
        {"device": "COM1", "description": "通信端口", "vid": None},
        {"device": "COM7", "description": "Bluetooth 链接上的标准串行", "vid": None},
        {"device": "COM12", "description": "USB-SERIAL CH340 (COM12)", "vid": 0x1A86, "pid": 0x7523},
        {"device": "COM3", "description": "Silicon Labs CP210x", "vid": 0x10C4},
    ]
    assert pick_serial_port(ports) == "COM12"
    assert pick_serial_port([{"device": "COM1", "description": "通信端口", "vid": None}]) is None


def test_decode_gbk_text() -> None:
    assert decode_text_bytes("书写测试\n".encode("gbk")) == "书写测试\n"
    assert decode_text_bytes("﻿书写".encode("utf-8")) == "书写"


# ---------------------------------------------------------------------------
# Controller against MockGrbl
# ---------------------------------------------------------------------------


def _wait_idle(ctrl: MachineController, timeout: float = 4.0) -> None:
    deadline = time.monotonic() + timeout
    while ctrl.machine_state != MachineState.IDLE and time.monotonic() < deadline:
        time.sleep(0.02)
    time.sleep(0.15)


@pytest.fixture()
def kx_ctrl(tmp_path: Path):
    ctrl = MachineController(EventBus(), Database(tmp_path / "a.db"), mock_speed_multiplier=50.0)
    prof = _builtin("kx_grbl_stepper_z").model_copy(
        update={
            "grbl_expected": {"$13": 1},  # mock firmware reports in inches
            "macros": [MachineMacro(name="回原点", gcode="G0 X0 Y0")],
        }
    )
    ctrl.connect("MOCK", 115200, prof, mock=True)
    yield ctrl
    ctrl.disconnect()


def test_controller_inch_reports_page_jog_and_z_pen(kx_ctrl: MachineController) -> None:
    ctrl = kx_ctrl
    assert ctrl.get_status_snapshot()["report_inches"] is True
    assert ctrl.get_status_snapshot()["pen"] == "up"

    ctrl.jog(10.0, 20.0)  # page: right 10, down 20
    _wait_idle(ctrl)
    ctrl._query_status_sync(timeout=0.5)
    snap = ctrl.get_status_snapshot()
    assert snap["wpos"]["x"] == pytest.approx(10.0, abs=0.05)
    assert snap["wpos"]["y"] == pytest.approx(-20.0, abs=0.05)
    assert snap["page_pos"]["y"] == pytest.approx(20.0, abs=0.05)

    assert ctrl.set_pen("down")["pen"] == "down"
    ctrl._query_status_sync(timeout=0.5)
    assert ctrl.get_status_snapshot()["pen"] == "down"
    assert ctrl.set_pen("up")["pen"] == "up"

    with pytest.raises(ValueError):
        ctrl.jog(0.0, -50.0)  # above the paper top: outside the workspace


def test_controller_z_jog_macro_and_firmware_write(kx_ctrl: MachineController) -> None:
    ctrl = kx_ctrl
    ctrl.jog(0.0, 0.0, dz=1.5)
    _wait_idle(ctrl)
    ctrl._query_status_sync(timeout=0.5)
    assert ctrl.get_status_snapshot()["wpos"]["z"] == pytest.approx(1.5, abs=0.05)

    ctrl.jog(5.0, 5.0)
    _wait_idle(ctrl)
    res = ctrl.run_macro(0)
    assert res["lines"] == ["G0 X0 Y0"]
    ctrl._query_status_sync(timeout=0.5)
    assert ctrl.get_status_snapshot()["wpos"]["x"] == pytest.approx(0.0, abs=0.05)
    with pytest.raises(ValueError):
        ctrl.run_macro(3)

    out = ctrl.write_grbl_settings({"$13": 0, "110": 4000})
    assert out["written"] == ["$13=0", "$110=4000"]
    assert ctrl.grbl_settings[13] == 0.0 and ctrl.grbl_settings[110] == 4000.0
    assert ctrl.get_status_snapshot()["report_inches"] is False
    with pytest.raises(ValueError):
        ctrl.write_grbl_settings({"$x": 1})


def test_controller_legacy_jog_and_line_mode(tmp_path: Path) -> None:
    ctrl = MachineController(EventBus(), Database(tmp_path / "b.db"), mock_speed_multiplier=50.0)
    prof = _builtin("kx_grbl_stepper_z").model_copy(update={"legacy_grbl": True, "stream_mode": "line"})
    ctrl.connect("MOCK", 115200, prof, mock=True)
    try:
        assert ctrl.jog(3.0, 4.0)["legacy"] is True  # G91 G1 … / G90 instead of $J=
        _wait_idle(ctrl)
        ctrl._query_status_sync(timeout=0.5)
        assert ctrl.get_status_snapshot()["wpos"]["y"] == pytest.approx(-4.0, abs=0.05)
        assert ctrl.streamer.max_lines == 1
    finally:
        ctrl.disconnect()


def test_textual_errors_alarms_and_build_info_parsing() -> None:
    e1 = parse_grbl_line("error: Setting disabled")
    assert e1.kind == "error" and e1.code == 5
    e2 = parse_grbl_line("error: Unsupported command")
    assert e2.kind == "error" and e2.code == 20
    e3 = parse_grbl_line("error: Invalid gcode ID:24")
    assert e3.kind == "error" and e3.code == 24
    e4 = parse_grbl_line("error: Some vendor custom error")
    assert e4.kind == "error" and e4.code == 0 and "vendor custom error" in e4.message

    a1 = parse_grbl_line("ALARM: Abort during cycle")
    assert a1.kind == "alarm" and a1.code == 3
    a2 = parse_grbl_line("ALARM: Hard limit")
    assert a2.kind == "alarm" and a2.code == 1

    ver, planner, rx_buf, opts = parse_build_info(
        ["[VER:1.1f.20240527:]", "[OPT:VMHL,15,512]", "ok"]
    )
    assert (ver, planner, rx_buf, opts) == ("1.1f", 15, 512, "VMHL")

    st = parse_status_line("<Idle|MPos:0.000,0.000,0.000|Bf:15,512|FS:0,0|Ov:100,100,100|A:S>")
    assert st is not None and st.accessories == "S" and st.rx_avail == 512


def test_kuixiang_vendor_firmware_quirks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Real Kuixiang GRBL 1.1f.20240527 quirks:
    - no DTR boot welcome banner (version read from $I)
    - $13=1 in $$ yet status & G92 report in millimetres (not inches)
    - textual `error: Setting disabled` / `ALARM: Abort during cycle`
    - $20=0, $22=0 (no limit switches -> free jog alignment + clear $H guard)
    """
    ctrl = MachineController(EventBus(), Database(tmp_path / "kx.db"), mock_speed_multiplier=50.0)
    prof = _builtin("kx_grbl_stepper_z").model_copy(
        update={
            "grbl_expected": {
                "$3": 2.0,
                "$13": 1.0,
                "$20": 0.0,
                "$22": 0.0,
                "$32": 1.0,
                "$35": 1.0,
                "$100": 80.0,
                "$101": 160.0,
                "$102": 180.0,
            }
        }
    )

    def _make_kx_mock(profile, speed_multiplier=10.0):
        return MockGrblTransport(
            profile=profile,
            speed_multiplier=speed_multiplier,
            ignore_report_inches=True,
            textual_errors=True,
            emit_welcome_on_open=False,
        )

    monkeypatch.setattr("inkcraft.grbl.controller.MockGrblTransport", _make_kx_mock)
    ctrl.connect("MOCK", 115200, prof, mock=True)
    try:
        snap = ctrl.get_status_snapshot()
        # Zero-motion G92 probe detects mm reporting despite $13=1
        assert snap["report_inches"] is False
        assert ctrl.report_inches is False
        assert snap["grbl_version"] == "1.1h"

        # 10mm jog stays 10.0mm (NOT 254.0mm!)
        ctrl.jog(10.0, 5.0)
        _wait_idle(ctrl)
        ctrl._query_status_sync(timeout=0.5)
        snap = ctrl.get_status_snapshot()
        assert snap["wpos"]["x"] == pytest.approx(10.0, abs=0.05)
        assert snap["wpos"]["y"] == pytest.approx(-5.0, abs=0.05)

        # Free positioning jog left/up past 0 is allowed when $20=0, $22=0
        ctrl.jog(-30.0, -25.0)
        _wait_idle(ctrl)
        ctrl._query_status_sync(timeout=0.5)
        assert ctrl.get_status_snapshot()["wpos"]["x"] == pytest.approx(-20.0, abs=0.05)
        assert ctrl.get_status_snapshot()["wpos"]["y"] == pytest.approx(20.0, abs=0.05)

        # Pure Z jog works regardless of XY coordinates
        ctrl.jog(0.0, 0.0, dz=1.5)
        _wait_idle(ctrl)
        ctrl._query_status_sync(timeout=0.5)
        assert ctrl.get_status_snapshot()["wpos"]["z"] == pytest.approx(1.5, abs=0.05)

        # $H fails fast with clear Chinese explanation when $22=0
        with pytest.raises(ValueError, match="\\$22=0"):
            ctrl.home()

        # Textual error from firmware fails immediately instead of hanging until timeout
        t0 = time.monotonic()
        with pytest.raises(RuntimeError, match="error:5"):
            ctrl.send_raw_command("$H")
        assert time.monotonic() - t0 < 1.5

        # move_to(..., space="page") maps page coords to negative Y on top_left + y_axis="up"
        ctrl.zero(["X", "Y"])
        res = ctrl.move_to(12.0, 15.0, space="page")
        assert res["target"] == {"x": 12.0, "y": -15.0}
        assert res["wpos"]["y"] == pytest.approx(-15.0, abs=0.1)

        # E-stop while pen already up at Z=0 must not over-travel Z below 0
        ctrl.set_pen("up")
        ctrl.estop()
        ctrl._query_status_sync(timeout=0.5)
        assert ctrl.get_status_snapshot()["mpos"]["z"] == pytest.approx(0.0, abs=0.05)
        ctrl.unlock()
        assert ctrl.machine_state == MachineState.IDLE

        # Updating active profile while idle immediately updates streamer mode/buffer
        line_prof = prof.model_copy(update={"stream_mode": "line", "rx_buffer": 64})
        assert ctrl.update_active_profile(line_prof) is True
        assert ctrl.streamer.max_lines == 1
        assert ctrl.streamer.rx_buffer == 64
    finally:
        ctrl.disconnect()


# ---------------------------------------------------------------------------
# Writer mix (多字体按概率混写)
# ---------------------------------------------------------------------------


def test_mixed_selector_uses_all_writers() -> None:
    from hwfont_sdk.reader import HwFontReader

    from inkcraft.writers.selector import MixedVariantSelector, VariantSelector

    fonts = [f for f in sorted((ROOT / "fonts").glob("*.hwfont")) if not f.name.startswith("personal")][:2]
    readers = [HwFontReader(f) for f in fonts]
    sample = next(
        ch for ch in "的一是不了人我在有他这中大来上国个到说们为子和你地出道也时年得就那要下以生会自着去之过家学对可"
        if all(r.variants(ch) for r in readers)
    )
    members = [(VariantSelector(r), 50.0, float(r.meta.units_per_em), float(r.meta.baseline_y)) for r in readers]
    mixed = MixedVariantSelector(members)
    rng = np.random.default_rng(7)
    seen = set()
    for _ in range(60):
        g = mixed.select(sample, rng)
        assert g is not None and g.strokes
        seen.add(tuple(np.round(g.strokes[0][0], 3)))
    assert len(seen) >= 2
    assert isinstance(mixed.clone(), MixedVariantSelector)
