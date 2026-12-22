"""Step calibration maths and pen trial levels. Pure functions: no motion, no I/O."""

from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:  # avoid import cycle: api -> gcode -> machine -> api
    from inkcraft.api.schemas import MachineProfile, PenConfig

Direction = Literal["horizontal", "vertical"]

STEP_KEYS = (100, 101)
# A larger deviation is a misread ruler or a typo, not a step error.
MAX_DEVIATION = 0.20
# Below what can be read off an ordinary ruler.
RULER_TOLERANCE_MM = 0.3

_S_WORD_RE = re.compile(r"(S\s*)(\d+(?:\.\d+)?)", re.IGNORECASE)
_LEVELS_EACH_SIDE = 2
_FEED_FACTORS = (0.6, 0.8, 1.0, 1.25)
_MIN_FEED = 100.0


def step_key(profile: MachineProfile, direction: Direction) -> int:
    """Firmware setting (100 = X, 101 = Y) that scales a line drawn in ``direction`` on paper."""
    return 101 if (direction == "horizontal") == bool(profile.swap_xy) else 100


@dataclass(frozen=True, slots=True)
class AxisCorrection:
    direction: Direction
    key: int
    commanded_mm: float
    measured_mm: float
    old_steps: float
    new_steps: float
    needed: bool  # False: the deviation is within reading accuracy


def correct_steps(
    profile: MachineProfile,
    direction: Direction,
    commanded_mm: float,
    measured_mm: float,
    settings: dict[int, float],
) -> AxisCorrection:
    """``new = old * commanded / measured``. Raises ValueError when that would be unsafe."""
    label = "水平" if direction == "horizontal" else "竖直"
    key = step_key(profile, direction)
    old = settings.get(key)
    if old is None or not math.isfinite(old) or old <= 0:
        raise ValueError(f"没有读到固件步数 ${key}，不能计算新步数；请先重新连接写字机")
    if not math.isfinite(measured_mm) or measured_mm <= 0:
        raise ValueError(f"请填写{label}线段的实测长度")
    if abs(measured_mm - commanded_mm) > commanded_mm * MAX_DEVIATION:
        raise ValueError(
            f"{label}线段应为 {commanded_mm:g} mm，实测 {measured_mm:g} mm，相差超过 "
            f"{MAX_DEVIATION:.0%}；请确认量的是两端刻度之间的距离，并检查单位和数字"
        )
    needed = abs(measured_mm - commanded_mm) > RULER_TOLERANCE_MM
    new = round(old * commanded_mm / measured_mm, 3) if needed else old
    return AxisCorrection(direction, key, commanded_mm, measured_mm, old, new, needed)


@dataclass(frozen=True, slots=True)
class PenLevel:
    """One pen pressure of the trial grid: a Z height, a servo S value, or a laser power."""

    value: float
    pen: PenConfig


@dataclass(frozen=True, slots=True)
class PenTrialPlan:
    setting: Literal["z_down_mm", "servo_down", "laser_power"]
    levels: list[PenLevel]  # lightest first
    feeds: list[float]  # slowest first
    current_level: int
    current_feed: int
    level_step: float
    level_step_max: float
    note: str | None = None


def _feeds(profile: MachineProfile, settings: dict[int, float]) -> tuple[list[float], int]:
    limits = [float(profile.feed_travel)]
    limits += [settings[k] for k in (110, 111) if settings.get(k, 0) > 0]
    current = max(_MIN_FEED, float(profile.feed_draw))
    out: list[float] = []
    for factor in _FEED_FACTORS:
        feed = current if factor == 1.0 else round(current * factor / 50.0) * 50.0
        if factor != 1.0:
            feed = max(_MIN_FEED, feed)
            if factor > 1.0 and feed > min(limits):
                continue
        if feed not in out:
            out.append(feed)
    out.sort()
    return out, out.index(current)


def _around(current: float, step: float, heavier: float) -> list[float]:
    return [
        current + heavier * step * k for k in range(-_LEVELS_EACH_SIDE, _LEVELS_EACH_SIDE + 1)
    ]


def plan_pen_trial(
    profile: MachineProfile, settings: dict[int, float], level_step: float | None = None
) -> PenTrialPlan:
    """Pen pressures around the current one, lightest first, and speeds around ``feed_draw``.

    Raises ValueError if the profile leaves no safe range.
    """
    pen = profile.pen
    feeds, current_feed = _feeds(profile, settings)

    def build(
        setting: Literal["z_down_mm", "servo_down", "laser_power"],
        levels: list[PenLevel],
        current: float,
        step: float,
        step_max: float,
        note: str | None = None,
    ) -> PenTrialPlan:
        index = min(range(len(levels)), key=lambda i: abs(levels[i].value - current))
        return PenTrialPlan(
            setting, levels, feeds, index, current_feed, round(step, 3), round(step_max, 3), note
        )

    def chosen(default: float, step_max: float) -> float:
        return min(step_max, default if level_step is None else max(step_max / 50.0, level_step))

    if pen.mode == "z":
        travel = abs(pen.z_down_mm - pen.z_up_mm)
        if travel < 0.5:
            raise ValueError("抬笔与落笔高度相差不到 0.5 mm，请先在机器参数中设好这两个高度")
        # Two steps of a tenth keep even the lightest level nearer to "down" than to "up"; pen state
        # tracking, and with it the lift on an E-Stop, relies on that.
        step_max = min(0.5, travel / 10.0)
        step = chosen(0.2, step_max)
        heavier = 1.0 if pen.z_down_mm > pen.z_up_mm else -1.0
        values = [round(v, 3) for v in _around(pen.z_down_mm, step, heavier)]
        levels = [PenLevel(v, pen.model_copy(update={"z_down_mm": v})) for v in values]
        return build("z_down_mm", levels, pen.z_down_mm, step, step_max)

    max_s = settings.get(30, 0.0) if settings.get(30, 0.0) > 0 else math.inf

    if pen.mode == "laser":
        power = int(pen.laser_power)
        if power <= 0:
            raise ValueError("当前激光功率为 0，请先在机器参数中设置功率")
        step_max = max(1.0, power * 0.1)
        step = max(1.0, chosen(power * 0.1, step_max))
        top = min(max_s, 100000)
        ints = sorted({round(v) for v in _around(power, step, 1.0) if v >= 1 and (v <= top or v == power)})
        levels = [PenLevel(float(v), pen.model_copy(update={"laser_power": v})) for v in ints]
        return build("laser_power", levels, float(power), step, step_max)

    down = pen.servo_down.strip() or "M3 S90"
    match = _S_WORD_RE.search(down)
    if match is None:
        return build(
            "servo_down", [PenLevel(0.0, pen)], 0.0, 0.0, 0.0,
            "落笔指令里没有 S 值，无法改变落笔轻重，因此只试书写速度",
        )
    current = float(match.group(2))
    up_match = _S_WORD_RE.search(pen.servo_up)
    up = float(up_match.group(2)) if up_match else 0.0  # M5 = PWM off
    travel = abs(current - up)
    if travel < 5.0:
        raise ValueError("抬笔与落笔的 S 值太接近，请先在机器参数中设好抬落笔指令")
    step_max = max(1.0, travel * 0.1)
    step = max(1.0, chosen(travel * 0.04, step_max))
    heavier = 1.0 if current > up else -1.0

    def command(value: float) -> str:
        return down[: match.start(2)] + f"{value:g}" + down[match.end(2) :]

    seen: list[float] = []
    for v in _around(current, step, heavier):
        value = v if v == current else float(round(v))
        in_range = value == current or (value > 0 and value <= max_s and (value - up) * heavier > 0)
        if in_range and value not in seen:
            seen.append(value)
    levels = [PenLevel(v, pen.model_copy(update={"servo_down": command(v)})) for v in seen]
    return build("servo_down", levels, current, step, step_max)
