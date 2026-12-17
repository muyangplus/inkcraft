"""GRBL ``$$`` settings parsing and profile compatibility checks."""

from __future__ import annotations

import re
from typing import Any

from typing import TYPE_CHECKING

if TYPE_CHECKING:  # avoid import cycle: api -> gcode -> machine -> api
    from inkcraft.api.schemas import MachineProfile

_SETTING_RE = re.compile(r"^\$(\d+)\s*=\s*(-?[0-9.]+)")
_G92_RE = re.compile(r"^\[G92:\s*(-?[0-9.]+),(-?[0-9.]+)(?:,(-?[0-9.]+))?\]$", re.IGNORECASE)

GRBL_SETTING_NAMES: dict[int, str] = {
    0: "步进脉冲时间 (µs)", 1: "步进空闲延时 (ms)", 2: "步进端口反相", 3: "方向端口反相",
    4: "使能反相", 5: "限位反相", 6: "探针反相", 10: "状态报告掩码", 11: "转角偏差",
    12: "圆弧精度", 13: "以英寸报告", 20: "软限位", 21: "硬限位", 22: "回零使能",
    23: "回零方向反相", 24: "回零定位速度", 25: "回零搜索速度", 26: "回零去抖", 27: "回零退离",
    30: "主轴最大转速", 31: "主轴最小转速", 32: "激光模式", 35: "扩展模式/定制开关",
    100: "X 步/mm", 101: "Y 步/mm", 102: "Z 步/mm", 110: "X 最大速率", 111: "Y 最大速率",
    112: "Z 最大速率", 120: "X 加速度", 121: "Y 加速度", 122: "Z 加速度",
    130: "X 最大行程", 131: "Y 最大行程", 132: "Z 最大行程",
}

# Settings whose drift means "this is not the machine the profile was made for".
CRITICAL_KEYS = (3, 13, 100, 101, 102)


def parse_setting_line(line: str) -> tuple[int, float] | None:
    m = _SETTING_RE.match(line.strip())
    if not m:
        return None
    try:
        return int(m.group(1)), float(m.group(2))
    except ValueError:
        return None


def parse_settings(lines: list[str]) -> dict[int, float]:
    out: dict[int, float] = {}
    for ln in lines:
        kv = parse_setting_line(ln)
        if kv is not None:
            out[kv[0]] = kv[1]
    return out


def report_scale(settings: dict[int, float]) -> float:
    """Factor turning reported positions into mm (``$13=1`` reports inches)."""
    return 25.4 if int(settings.get(13, 0)) == 1 else 1.0


def parse_g92_offset(lines: list[str]) -> tuple[float, float, float] | None:
    """Extract ``[G92:x,y,z]`` from ``$#`` parameter lines."""
    for ln in lines:
        m = _G92_RE.match(ln.strip())
        if m:
            try:
                return (
                    float(m.group(1)),
                    float(m.group(2)),
                    float(m.group(3)) if m.group(3) is not None else 0.0,
                )
            except ValueError:
                return None
    return None


def infer_report_scale_from_probe(raw_wpos_x: float) -> float | None:
    """Infer actual GRBL reporting scale from a zero-motion ``G21`` + ``G92 X25.4`` probe.

    Standard GRBL with ``$13=1`` reports ``WPos.x == 1.0`` (inches); vendor builds such as
    Kuixiang 1.1f keep reporting millimetres (``WPos.x == 25.4``) even when ``$13=1``.
    """
    if abs(raw_wpos_x - 1.0) <= 0.15:
        return 25.4
    if abs(raw_wpos_x - 25.4) <= 1.0:
        return 1.0
    return None


def expected_settings(profile: MachineProfile) -> dict[int, float]:
    out: dict[int, float] = {}
    for k, v in profile.grbl_expected.items():
        key = str(k).lstrip("$")
        if key.isdigit():
            out[int(key)] = float(v)
    return out


def check_settings(profile: MachineProfile, settings: dict[int, float]) -> list[dict[str, Any]]:
    """Return warnings ``{code, message, severity}`` for the connected firmware."""
    warns: list[dict[str, Any]] = []
    if not settings:
        return warns
    if profile.pen.mode == "servo" and int(settings.get(32, 0)) == 1:
        warns.append({
            "code": "GRBL_LASER_MODE",
            "message": "舵机抬笔模式下检测到 $32=1（激光模式），G0 空移时 PWM 会被关闭导致落笔异常，建议设置 $32=0",
            "severity": "warn",
        })
    if profile.pen.mode == "laser" and int(settings.get(32, 0)) == 0:
        warns.append({
            "code": "GRBL_LASER_MODE_OFF",
            "message": "激光笔控建议开启 $32=1：空移 (G0) 时自动关闭激光，避免拖出连线",
            "severity": "warn",
        })
    if profile.pen.mode == "z" and 1 in settings:
        idle_ms = int(settings[1])
        if 0 < idle_ms < 255:
            max_delay = max(
                int(profile.pen.dwell_ms),
                int(profile.pen.down_delay_ms),
                int(profile.pen.up_delay_ms),
            )
            if max_delay >= idle_ms:
                warns.append({
                    "code": "GRBL_STEP_IDLE_DROP",
                    "message": (
                        f"固件 $1={idle_ms}ms 会在静止超过 {idle_ms}ms 后断电释放步进电机，"
                        f"当前抬落笔停顿 ({max_delay}ms) 会导致弹簧笔架在落笔后立即弹回；"
                        "建议将抬落笔停顿设为 0 ms，或在固件参数中设为 $1=255"
                    ),
                    "severity": "warn",
                })
            else:
                warns.append({
                    "code": "GRBL_STEP_IDLE_INFO",
                    "message": (
                        f"固件 $1={idle_ms}ms（静止 {idle_ms}ms 后释放步进保持力矩），连续书写正常；"
                        "若点击「落笔」静止测试时笔架自动弹回，可将 $1 设为 255 保持锁紧"
                    ),
                    "severity": "info",
                })
    if 10 in settings and (int(settings[10]) & 2) == 0:
        warns.append({
            "code": "GRBL_NO_BUFFER_REPORT",
            "message": "$10 未开启缓冲区状态 (Bf)，流控仍可用但 UI 缓冲显示不可用",
            "severity": "info",
        })
    for key, want in sorted(expected_settings(profile).items()):
        if key not in CRITICAL_KEYS or key not in settings:
            continue
        have = settings[key]
        if abs(have - want) > max(1e-6, abs(want) * 1e-3):
            name = GRBL_SETTING_NAMES.get(key, "")
            warns.append({
                "code": "GRBL_SETTING_MISMATCH",
                "message": f"${key}（{name}）固件值 {have:g} 与配置期望 {want:g} 不一致，请确认连接的是否为该机器",
                "severity": "warn",
            })
    return warns
