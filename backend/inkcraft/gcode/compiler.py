"""GRBL 1.1 G-code compiler supporting servo (M3/M5) and stepper Z-axis pen lifters."""

from __future__ import annotations

from dataclasses import dataclass, field
import math

from inkcraft.api.schemas import ComposedPage, MachineProfile, StrokeItem
from inkcraft.gcode.optimizer import (
    WorkspaceBoundsError,
    check_bounds,
    stroke_draw_time_s,
    trapezoidal_time_s,
)
from inkcraft.gcode.brush import active_brush, brush_path
from inkcraft.machine.alignment import (
    TRAVEL_TOLERANCE_MM,
    PaperAlignment,
    check_travel,
    travel_excess_mm,
)
from inkcraft.gcode.pens import PenRun
from inkcraft.machine.geometry import make_frame, frame_page_to_machine, page_to_machine


@dataclass
class CompiledGcode:
    """Compiled G-code program with bidirectional line <-> stroke mapping."""

    lines: list[str]
    line_to_stroke: list[int]
    stroke_to_line: dict[int, int]
    est_s: float
    draw_mm: float
    travel_mm: float
    stroke_start_xy: dict[int, tuple[float, float]] = field(default_factory=dict)
    page_w_mm: float = 0.0
    page_h_mm: float = 0.0
    alignment_id: str | None = None  # The sheet position these coordinates are meant for.
    pen_runs: list[PenRun] = field(default_factory=list)
    # Added to the coordinates of each pen (by index) for where its nib sits; other pens have none.
    pen_shifts: dict[int, tuple[float, float]] = field(default_factory=dict)

    def to_text(self) -> str:
        return "\n".join(self.lines) + ("\n" if self.lines else "")

    def to_download_text(self, pen_colors: list[str]) -> str:
        """Text for other G-code senders, which stop at ``M0`` for each pen change.

        The program sent to the machine has no ``M0``: there the job controller does the waiting.
        """
        if not pen_colors or not self.pen_runs:
            return self.to_text()

        def label(pen: int) -> str:
            return f"pen {pen + 1} {pen_colors[pen]}" if pen < len(pen_colors) else f"pen {pen + 1}"

        out = [f"(start with {label(self.pen_runs[0].pen)})"]
        begin = 0
        for run, following in zip(self.pen_runs, self.pen_runs[1:]):
            out += self.lines[begin : run.end_line]
            out += [f"(change to {label(following.pen)})", "M0"]
            begin = run.end_line
        out += self.lines[begin:]
        return "\n".join(out) + "\n"

    def run_at(self, stroke: int) -> PenRun | None:
        """The pen run ``stroke`` belongs to; past the last stroke, the last run."""
        found = None
        for run in self.pen_runs:
            if found is None or run.first_stroke <= stroke:
                found = run
        return found

    def run_after(self, stroke: int) -> PenRun | None:
        return next((r for r in self.pen_runs if r.first_stroke > stroke), None)


def _fmt_dwell(dwell_ms: int) -> str | None:
    if dwell_ms <= 0:
        return None
    sec = dwell_ms / 1000.0
    return f"G4 P{sec:.3f}".rstrip("0").rstrip(".")


def _fmt_coord(val: float) -> str:
    text = f"{val:.3f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def pen_up_command(profile: MachineProfile) -> str:
    pen = profile.pen
    if pen.mode == "z":
        return f"G0 Z{_fmt_coord(pen.z_up_mm)}"
    if pen.mode == "laser":
        return "M5"
    return pen.servo_up.strip() or "M5"


def pen_down_command(profile: MachineProfile, z_mm: float | None = None) -> str:
    pen = profile.pen
    if pen.mode == "z":
        return f"G1 Z{_fmt_coord(pen.z_down_mm if z_mm is None else z_mm)} F{int(round(pen.z_feed))}"
    if pen.mode == "laser":
        return f"M3 S{int(pen.laser_power)}"
    return pen.servo_down.strip() or "M3 S90"


# What every coordinate sent from here is meant in
ABSOLUTE_MM = ("G21", "G90")


def pen_up_commands(profile: MachineProfile, *, include_dwell: bool = True) -> list[str]:
    """Lift: [pause before lifting] -> lift -> [settle]."""
    cmds: list[str] = []
    if include_dwell:
        pre = _fmt_dwell(profile.pen.up_delay_ms)
        if pre:
            cmds.append(pre)
    cmds.append(pen_up_command(profile))
    if include_dwell:
        dwell = _fmt_dwell(profile.pen.dwell_ms)
        if dwell:
            cmds.append(dwell)
    return cmds


def manual_pen_up_commands(profile: MachineProfile, *, include_dwell: bool = True) -> list[str]:
    """Lift outside a compiled page, where a console command or macro may have left relative or inch mode."""
    return [*ABSOLUTE_MM, *pen_up_commands(profile, include_dwell=include_dwell)]


def pen_down_commands(
    profile: MachineProfile, *, include_dwell: bool = True, z_mm: float | None = None
) -> list[str]:
    """Lower: lower -> [settle + pause after touching the paper]. ``z_mm``: a height of its own."""
    cmds: list[str] = [pen_down_command(profile, z_mm)]
    if include_dwell:
        dwell = _fmt_dwell(profile.pen.dwell_ms + profile.pen.down_delay_ms)
        if dwell:
            cmds.append(dwell)
    return cmds


def pen_timing_s(profile: MachineProfile) -> tuple[float, float]:
    """Seconds spent per (pen-down, pen-up) action, excluding Z travel."""
    pen = profile.pen
    return ((pen.dwell_ms + pen.down_delay_ms) / 1000.0, (pen.dwell_ms + pen.up_delay_ms) / 1000.0)


def map_page_to_machine(
    x_mm: float,
    y_mm: float,
    page_width_mm: float,
    page_height_mm: float,
    profile: MachineProfile,
) -> tuple[float, float]:
    """Map page-space coordinates (mm, top-left origin) to machine work coordinates."""
    return page_to_machine(x_mm, y_mm, page_width_mm, page_height_mm, profile)


def split_custom_gcode(text: str) -> list[str]:
    """Split user G-code (newline or ';' separated, 奎享 style) into clean lines."""
    out: list[str] = []
    for chunk in (text or "").replace("\r", "\n").replace(";", "\n").split("\n"):
        line = chunk.split("(")[0].strip()
        if line:
            out.append(line.upper())
    return out


def _segment_time_s(dist_mm: float, feed_mm_min: float, accel_mm_s2: float = 1500.0) -> float:
    """Trapezoidal velocity profile duration estimate for a linear segment."""
    return trapezoidal_time_s(dist_mm, feed_mm_min, accel_mm_s2)


def draw_feed(profile: MachineProfile, length_mm: float, dz_mm: float) -> int:
    """Speed of a drawing move that also changes the pen height, which may not exceed ``z_feed``."""
    feed = float(profile.feed_draw)
    if dz_mm:
        path = math.hypot(length_mm, dz_mm)
        feed = min(feed, float(profile.pen.z_feed) * path / abs(dz_mm))
    return int(round(max(100.0, feed)))


@dataclass(slots=True)
class _FusedStroke:
    pen: int
    pts: list[float]
    writing: bool  # handwriting rather than a border or chart line
    flipped: bool


def _fuse_touching_strokes(strokes: list[StrokeItem], *, tol_mm: float = 0.02) -> list[_FusedStroke]:
    """Merge consecutive strokes of the same pen that touch within ``tol_mm``, which avoids
    redundant pen lifts."""
    fused: list[_FusedStroke] = []
    for item in strokes:
        pts = item.pts
        if len(pts) < 4:
            continue
        writing = not item.reversible and item.kind != "rule"
        if fused:
            last = fused[-1]
            gap = math.hypot(pts[0] - last.pts[-2], pts[1] - last.pts[-1])
            if last.pen == item.pen and gap <= tol_mm:
                last.pts += pts[2:]
                last.writing = last.writing and writing
                continue
        fused.append(_FusedStroke(item.pen, list(pts), writing, item.flipped))
    return fused


def select_strokes(page: ComposedPage, selection: list[int] | None) -> ComposedPage:
    """``page`` with only the strokes in ``selection``, or unchanged without one.

    Indices count the strokes that can be drawn, as in the f32 paths the canvas shows.
    """
    if selection is None:
        return page
    drawable = [st for st in page.strokes if len(st.pts) >= 4]
    wanted = sorted(set(selection))
    if not wanted or wanted[0] < 0 or wanted[-1] >= len(drawable):
        raise ValueError("选中的笔画超出本页范围")
    strokes = [drawable[i] for i in wanted]
    xs = [x for st in strokes for x in st.pts[0::2]]
    ys = [y for st in strokes for y in st.pts[1::2]]
    return page.model_copy(update={"strokes": strokes, "bbox": [min(xs), min(ys), max(xs), max(ys)]})


def page_stroke_count(page: ComposedPage) -> int:
    """Number of pen-down strokes ``page`` compiles to (stroke indices in jobs refer to these)."""
    return len(_fuse_touching_strokes(page.strokes))


def page_stroke_pens(page: ComposedPage) -> list[int]:
    """Pen of every stroke counted by :func:`page_stroke_count`."""
    return [stroke.pen for stroke in _fuse_touching_strokes(page.strokes)]


def compile_page_gcode(
    page: ComposedPage,
    profile: MachineProfile,
    *,
    validate_bounds: bool = True,
    alignment: PaperAlignment | None = None,
    pen_shifts: dict[int, tuple[float, float]] | None = None,
) -> CompiledGcode:
    """Compile an optimized ComposedPage into compact GRBL 1.1 G-code.

    ``alignment`` places the drawing on a sheet that was located by two marks. Parking places keep
    to ``profile``. ``pen_shifts`` comes from :func:`inkcraft.gcode.pens.nib_shifts`.
    """
    if alignment is not None:
        alignment.check_page(float(page.width_mm), float(page.height_mm))
    if validate_bounds:
        violations = check_bounds(page, profile.workspace_mm)
        if violations:
            raise WorkspaceBoundsError(
                f"Page {page.page_index} exceeds workspace ({profile.workspace_mm.x}x{profile.workspace_mm.y} mm)",
                violations,
            )

    lines: list[str] = []
    line_to_stroke: list[int] = []
    stroke_to_line: dict[int, int] = {}
    stroke_start_xy: dict[int, tuple[float, float]] = {}

    def emit(cmd: str, stroke_idx: int) -> None:
        lines.append(cmd)
        line_to_stroke.append(stroke_idx)

    # Preamble (pen is already lifted at start; no pre-lift dwell needed)
    for cmd in ("G21", "G90", "G17", "G94"):
        emit(cmd, -1)
    for cmd in pen_up_commands(profile, include_dwell=False):
        emit(cmd, -1)
    start_cmds = split_custom_gcode(profile.start_gcode)
    for cmd in [*start_cmds, *ABSOLUTE_MM] if start_cmds else []:  # it may have changed these modes
        emit(cmd, -1)

    drawing = alignment.applied_to(profile) if alignment is not None else profile
    frame = make_frame(drawing, page.width_mm, page.height_mm)
    parking = make_frame(profile, page.width_mm, page.height_mm)  # never follows the sheet
    draw_mm = 0.0
    travel_mm = 0.0
    est_s = 0.0
    cur_x, cur_y = 0.0, 0.0

    feed_travel_int = int(round(max(100.0, profile.feed_travel)))
    feed_draw_int = int(round(max(100.0, profile.feed_draw)))
    down_s, up_s = pen_timing_s(profile)
    z_down_t = 0.0
    z_up_t = 0.0
    if profile.pen.mode == "z":
        z_dist = abs(profile.pen.z_up_mm - profile.pen.z_down_mm)
        z_down_t = _segment_time_s(z_dist, profile.pen.z_feed, accel_mm_s2=4000.0)
        z_up_t = _segment_time_s(z_dist, max(profile.pen.z_feed, 6000.0), accel_mm_s2=4000.0)

    fused_strokes = _fuse_touching_strokes(page.strokes, tol_mm=0.02)
    shifts = pen_shifts or {}

    def place(stroke: _FusedStroke) -> list[tuple[float, float]]:
        dx, dy = shifts.get(stroke.pen, (0.0, 0.0))
        points = [
            frame_page_to_machine(frame, stroke.pts[i], stroke.pts[i + 1])
            for i in range(0, len(stroke.pts) - 1, 2)
        ]
        return [(x + dx, y + dy) for x, y in points] if dx or dy else points

    if alignment is not None and validate_bounds:
        check_travel(profile, [p for s in fused_strokes for p in place(s)])
    elif shifts and validate_bounds:
        excess = travel_excess_mm(profile, [p for s in fused_strokes if s.pen in shifts for p in place(s)])
        if excess > TRAVEL_TOLERANCE_MM:
            raise WorkspaceBoundsError(
                f"第 {page.page_index + 1} 页补偿笔尖偏移后，会超出写字机行程 {excess:.1f} mm；"
                "请把内容往纸张中间移一些",
                [],
            )
    brush = active_brush(profile)

    pen_runs: list[PenRun] = []
    run_pen, run_first = (fused_strokes[0].pen if fused_strokes else 0), 0
    change_x, change_y = frame_page_to_machine(
        parking, profile.pen_change_pos_mm.x, profile.pen_change_pos_mm.y
    )

    for idx, stroke in enumerate(fused_strokes):
        pen, points = stroke.pen, place(stroke)
        if pen != run_pen:
            # These lines belong to the stroke before them: -1 would read as the end of the page
            # and make a resumed job skip every remaining pen.
            for cmd in pen_up_commands(profile, include_dwell=False):
                emit(cmd, idx - 1)
            emit(f"G0 X{_fmt_coord(change_x)} Y{_fmt_coord(change_y)} F{feed_travel_int}", idx - 1)
            td = math.hypot(change_x - cur_x, change_y - cur_y)
            travel_mm += td
            est_s += _segment_time_s(td, profile.feed_travel)
            cur_x, cur_y = change_x, change_y
            pen_runs.append(PenRun(run_pen, run_first, len(lines)))
            run_pen, run_first = pen, idx

        x0, y0 = points[0]
        path: list[tuple[float, float, float | None]]
        if brush is not None and stroke.writing:
            path = list(brush_path(points, profile, brush, flipped=stroke.flipped))
        else:
            path = [(x, y, None) for x, y in points]
        cur_z = path[0][2]
        stroke_to_line[idx] = len(lines)
        stroke_start_xy[idx] = (round(x0, 3), round(y0, 3))

        # Rapid travel to stroke start (skip only if already at exact point)
        td = math.hypot(x0 - cur_x, y0 - cur_y)
        if td >= 1e-4 or idx == 0:
            emit(f"G0 X{_fmt_coord(x0)} Y{_fmt_coord(y0)} F{feed_travel_int}", idx)
            travel_mm += td
            est_s += _segment_time_s(td, profile.feed_travel)
            cur_x, cur_y = x0, y0

        # Pen down
        for cmd in pen_down_commands(profile, z_mm=cur_z):
            emit(cmd, idx)
        est_s += down_s + z_down_t

        # Draw segments with modal omission
        mapped_pts: list[float] = [x0, y0]
        feed: int | None = None
        for nx, ny, nz in path[1:]:
            seg_d = math.hypot(nx - cur_x, ny - cur_y)
            if seg_d < 1e-5:
                continue
            mapped_pts.extend((nx, ny))

            sx = _fmt_coord(nx)
            sy = _fmt_coord(ny)
            dz = nz - cur_z if nz is not None and cur_z is not None else 0.0
            z_word = [f"Z{_fmt_coord(nz)}"] if nz is not None and abs(dz) >= 1e-4 else []
            seg_feed = draw_feed(profile, seg_d, dz) if z_word else feed_draw_int
            if seg_feed != feed_draw_int:
                est_s += max(0.0, seg_d / seg_feed - seg_d / feed_draw_int) * 60.0
            if feed is None:
                emit(" ".join([f"G1 X{sx} Y{sy}", *z_word, f"F{seg_feed}"]), idx)
                feed = seg_feed
            else:
                parts: list[str] = []
                if abs(nx - cur_x) >= 1e-4:
                    parts.append(f"X{sx}")
                if abs(ny - cur_y) >= 1e-4:
                    parts.append(f"Y{sy}")
                parts += z_word
                if parts:
                    if seg_feed != feed:
                        parts.append(f"F{seg_feed}")
                        feed = seg_feed
                    emit(" ".join(parts), idx)
            cur_x, cur_y = nx, ny
            if z_word:
                cur_z = nz

        s_draw, s_time = stroke_draw_time_s(mapped_pts, profile.feed_draw, accel_mm_s2=1500.0)
        draw_mm += s_draw
        est_s += s_time

        # Pen up
        for cmd in pen_up_commands(profile):
            emit(cmd, idx)
        est_s += up_s + z_up_t

    # Epilogue: run end_gcode (re-lift if custom end_gcode or empty page) & park
    end_cmds = split_custom_gcode(profile.end_gcode)
    if end_cmds:
        for cmd in [*end_cmds, *ABSOLUTE_MM]:
            emit(cmd, -1)
        for cmd in pen_up_commands(profile, include_dwell=False):
            emit(cmd, -1)
    elif not fused_strokes:
        for cmd in pen_up_commands(profile, include_dwell=False):
            emit(cmd, -1)

    park_x, park_y = frame_page_to_machine(
        parking,
        profile.paper_change_pos_mm.x,
        profile.paper_change_pos_mm.y,
    )
    emit(f"G0 X{_fmt_coord(park_x)} Y{_fmt_coord(park_y)} F{feed_travel_int}", -1)
    td = math.hypot(park_x - cur_x, park_y - cur_y)
    travel_mm += td
    est_s += _segment_time_s(td, profile.feed_travel)

    if fused_strokes:
        pen_runs.append(PenRun(run_pen, run_first, len(lines)))

    return CompiledGcode(
        lines=lines,
        line_to_stroke=line_to_stroke,
        stroke_to_line=stroke_to_line,
        est_s=round(est_s, 2),
        draw_mm=round(draw_mm, 2),
        travel_mm=round(travel_mm, 2),
        stroke_start_xy=stroke_start_xy,
        page_w_mm=float(page.width_mm),
        page_h_mm=float(page.height_mm),
        alignment_id=alignment.alignment_id if alignment is not None else None,
        pen_runs=pen_runs,
        pen_shifts=dict(shifts),
    )


def compile_frame_gcode(
    bbox: list[float] | tuple[float, float, float, float],
    profile: MachineProfile,
    *,
    page_width_mm: float = 210.0,
    page_height_mm: float = 297.0,
) -> list[str]:
    """Compile pen-up Frame Check G-code tracing the page bounding box rectangle."""
    if len(bbox) != 4:
        raise ValueError("bbox must have 4 elements: [x0, y0, x1, y1]")
    x0, y0, x1, y1 = [float(v) for v in bbox]
    ws_x = float(profile.workspace_mm.x)
    ws_y = float(profile.workspace_mm.y)
    tol = 0.05
    if x0 < -tol or y0 < -tol or x1 > ws_x + tol or y1 > ws_y + tol:
        raise WorkspaceBoundsError(
            f"Frame bbox {[x0, y0, x1, y1]} exceeds workspace ({ws_x}x{ws_y} mm)",
            [
                {
                    "block_id": "frame",
                    "min_x": round(x0, 2),
                    "max_x": round(x1, 2),
                    "min_y": round(y0, 2),
                    "max_y": round(y1, 2),
                    "workspace_mm": {"x": ws_x, "y": ws_y},
                }
            ],
        )

    corners = [
        map_page_to_machine(x0, y0, page_width_mm, page_height_mm, profile),
        map_page_to_machine(x1, y0, page_width_mm, page_height_mm, profile),
        map_page_to_machine(x1, y1, page_width_mm, page_height_mm, profile),
        map_page_to_machine(x0, y1, page_width_mm, page_height_mm, profile),
        map_page_to_machine(x0, y0, page_width_mm, page_height_mm, profile),
    ]
    frame_feed = int(round(max(300.0, profile.feed_travel * 0.7)))

    lines: list[str] = ["G21", "G90", "G17", "G94"]
    lines.extend(pen_up_commands(profile))
    cx0, cy0 = corners[0]
    lines.append(f"G0 X{_fmt_coord(cx0)} Y{_fmt_coord(cy0)} F{frame_feed}")
    for cx, cy in corners[1:]:
        lines.append(f"G1 X{_fmt_coord(cx)} Y{_fmt_coord(cy)} F{frame_feed}")
    lines.append(f"G0 X0 Y0 F{frame_feed}")
    lines.append("G4 P0.1")
    return lines
