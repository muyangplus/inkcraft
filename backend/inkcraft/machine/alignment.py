"""Locating a sheet from two marks: where a printed form really lies under the pen.

A mark is one point known twice: on the page (from the layout) and in machine coordinates (from
moving the pen onto it). Two of them give the shift and the rotation that ``MachineProfile``
expresses as ``offset_mm`` and ``rotation_deg``, so the solution takes the place of those two for
as long as the sheet stays where it is. A third unknown, the scale, is only checked.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import TYPE_CHECKING

from inkcraft.machine.geometry import machine_bounds, machine_to_page

if TYPE_CHECKING:  # avoid import cycle: api -> gcode -> machine -> api
    from inkcraft.api.schemas import MachineProfile

MIN_MARK_DISTANCE_MM = 40.0
# Measured against printed distance between the marks.
SCALE_WARNING = 0.005
SCALE_LIMIT = 0.05
# Beyond this the marks were most likely mixed up.
MAX_ROTATION_DEG = 15.0
# Rounding and the width of the pen; a machine is never exactly as large as its profile says.
TRAVEL_TOLERANCE_MM = 1.0
PAGE_SIZE_TOLERANCE_MM = 0.5

Point = tuple[float, float]


class AlignmentError(ValueError):
    """The marks do not give a usable alignment, or it does not fit this page."""


@dataclass(frozen=True)
class AlignmentMark:
    page: Point
    machine: Point


@dataclass(frozen=True)
class PaperAlignment:
    """Where the sheet lies. Valid only for the work zero it was measured with."""

    alignment_id: str
    page_w: float
    page_h: float
    offset: Point
    rotation_deg: float
    # How the result compares with the profile and with the printed distance, for display.
    turned_deg: float
    page_distance_mm: float
    measured_distance_mm: float

    @property
    def scale_error(self) -> float:
        return self.measured_distance_mm / self.page_distance_mm - 1.0

    @property
    def needs_size_calibration(self) -> bool:
        return abs(self.scale_error) > SCALE_WARNING

    @property
    def residual_mm(self) -> float:
        """How far each mark is missed: the solution splits the error in length between both."""
        return abs(self.measured_distance_mm - self.page_distance_mm) / 2.0

    def applied_to(self, profile: MachineProfile) -> MachineProfile:
        """``profile`` with this sheet's shift and rotation in place of its own."""
        offset = type(profile.offset_mm)(x=self.offset[0], y=self.offset[1])
        return profile.model_copy(update={"offset_mm": offset, "rotation_deg": self.rotation_deg})

    def check_page(self, page_w: float, page_h: float) -> None:
        if (
            abs(page_w - self.page_w) > PAGE_SIZE_TOLERANCE_MM
            or abs(page_h - self.page_h) > PAGE_SIZE_TOLERANCE_MM
        ):
            raise AlignmentError(
                f"对位时的纸张是 {self.page_w:g}×{self.page_h:g} mm，本页是 {page_w:g}×{page_h:g} mm；"
                "请重新对位，或先清除对位"
            )


def check_marks(page_w: float, page_h: float, points: list[Point]) -> None:
    """Reject page points that cannot give a reliable rotation."""
    for x, y in points:
        if not (0.0 <= x <= page_w and 0.0 <= y <= page_h):
            raise AlignmentError(f"对位点 ({x:.1f}, {y:.1f}) 不在纸面内")
    if len(points) == 2:
        distance = math.dist(points[0], points[1])
        if distance < MIN_MARK_DISTANCE_MM:
            raise AlignmentError(
                f"两个对位点只相距 {distance:.1f} mm，至少需要 {MIN_MARK_DISTANCE_MM:g} mm；离得越远越准"
            )


def _normalised(angle: float) -> float:
    return math.remainder(angle, 360.0)


def solve_alignment(
    alignment_id: str,
    profile: MachineProfile,
    page_w: float,
    page_h: float,
    marks: tuple[AlignmentMark, AlignmentMark],
) -> PaperAlignment:
    """Invert ``page_to_machine`` for its offset and rotation; axes and mirrors stay as they are."""
    check_marks(page_w, page_h, [m.page for m in marks])

    def mirrored(p: Point) -> Point:
        return (
            page_w - p[0] if profile.invert_x else p[0],
            page_h - p[1] if profile.invert_y else p[1],
        )

    # Machine points in page axes, before any of the steps that move the drawing are undone.
    bare = profile.model_copy(
        update={
            "invert_x": False,
            "invert_y": False,
            "offset_mm": type(profile.offset_mm)(x=0.0, y=0.0),
            "rotation_deg": 0.0,
        }
    )
    p1, p2 = (mirrored(m.page) for m in marks)
    q1, q2 = (machine_to_page(*m.machine, page_w, page_h, bare) for m in marks)

    printed, measured = math.dist(p1, p2), math.dist(q1, q2)
    error = measured / printed - 1.0
    if abs(error) > SCALE_LIMIT:
        raise AlignmentError(
            f"纸面上两点相距 {printed:.1f} mm，写字机测得 {measured:.1f} mm，相差 {abs(error):.0%}；"
            "请确认笔尖对准的是所选的两个点"
        )
    rotation = _normalised(
        math.degrees(
            math.atan2(q2[1] - q1[1], q2[0] - q1[0]) - math.atan2(p2[1] - p1[1], p2[0] - p1[0])
        )
    )
    turned = _normalised(rotation - float(profile.rotation_deg))
    if abs(turned) > MAX_ROTATION_DEG:
        raise AlignmentError(
            f"算出纸张旋转了 {abs(turned):.1f}°，超过 {MAX_ROTATION_DEG:g}°；请检查两个点有没有对反，或把纸放正"
        )

    # Mirror, shift, rotate about the page centre: undo the rotation at the midpoint of the marks.
    cx, cy = page_w / 2.0, page_h / 2.0
    dx, dy = (q1[0] + q2[0]) / 2.0 - cx, (q1[1] + q2[1]) / 2.0 - cy
    cos_r, sin_r = math.cos(math.radians(rotation)), math.sin(math.radians(rotation))
    offset = (
        cx + dx * cos_r + dy * sin_r - (p1[0] + p2[0]) / 2.0,
        cy - dx * sin_r + dy * cos_r - (p1[1] + p2[1]) / 2.0,
    )
    return PaperAlignment(
        alignment_id=alignment_id,
        page_w=page_w,
        page_h=page_h,
        offset=offset,
        rotation_deg=rotation,
        turned_deg=turned,
        page_distance_mm=printed,
        measured_distance_mm=measured,
    )


def travel_excess_mm(profile: MachineProfile, points: list[Point]) -> float:
    """How far the outermost of ``points`` (machine coordinates) lies beyond the machine's travel."""
    x0, y0, x1, y1 = machine_bounds(profile)
    return max((max(x0 - x, x - x1, y0 - y, y - y1) for x, y in points), default=0.0)


def check_travel(profile: MachineProfile, points: list[Point]) -> None:
    excess = travel_excess_mm(profile, points)
    if excess > TRAVEL_TOLERANCE_MM:
        raise AlignmentError(
            f"按现在的对位，内容会超出写字机行程 {excess:.1f} mm；请移动纸张后重新设 0 点并对位"
        )
