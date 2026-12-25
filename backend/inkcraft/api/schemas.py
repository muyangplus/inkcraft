"""Contract v1 Pydantic schemas shared across REST API, WebSocket, Layout, and GRBL modules."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, WithJsonSchema, model_validator
from pydantic_core import PydanticCustomError


class ContractModel(BaseModel):
    """Serialized in full, so OpenAPI marks fields with defaults as always present in responses."""

    # JSON has no NaN or Infinity: once stored they come back as null and the record is unreadable.
    model_config = ConfigDict(json_schema_serialization_defaults_required=True, allow_inf_nan=False)


# [x0, y0, x1, y1]; only the published schema fixes the length.
BoxMM = Annotated[
    list[float],
    WithJsonSchema(
        {"type": "array", "prefixItems": [{"type": "number"}] * 4, "minItems": 4, "maxItems": 4}
    ),
]


# ---------------------------------------------------------------------------
# State Enums
# ---------------------------------------------------------------------------

class MachineState(StrEnum):
    DISCONNECTED = "DISCONNECTED"
    CONNECTING = "CONNECTING"
    IDLE = "IDLE"
    JOGGING = "JOGGING"
    FRAMING = "FRAMING"
    RUNNING = "RUNNING"
    HOLDING = "HOLDING"
    PAUSED = "PAUSED"
    PEN_CHANGE = "PEN_CHANGE"
    PAPER_CHANGE = "PAPER_CHANGE"
    ALARM = "ALARM"
    ESTOPPED = "ESTOPPED"
    ERROR = "ERROR"


GrblState = Literal[
    "Idle", "Run", "Hold:0", "Hold:1", "Jog", "Alarm", "Door", "Check", "Home", "Sleep"
]


class JobState(StrEnum):
    QUEUED = "QUEUED"
    PREPARING = "PREPARING"
    STREAMING = "STREAMING"
    PAUSED = "PAUSED"
    PEN_CHANGE = "PEN_CHANGE"
    WAIT_PAPER = "WAIT_PAPER"
    COMPLETED = "COMPLETED"
    ABORTED = "ABORTED"
    FAILED = "FAILED"


TaskKind = Literal["parse", "compose", "font_import", "font_supplement", "font_autofill"]
TaskState = Literal["pending", "running", "done", "failed"]
StrokeKind = Literal["text", "formula", "table", "chart", "rule", "frame"]
ImageRenderMode = Literal["major_outline", "outline", "hatch", "crosshatch", "sketch", "skip"]
TableBorderStyle = Literal["grid", "compact", "three_line", "horizontal", "dashed", "minimal", "none"]


# ---------------------------------------------------------------------------
# Basic Geometry Helpers
# ---------------------------------------------------------------------------

class Vec2(ContractModel):
    x: float = 0.0
    y: float = 0.0


class Vec3(ContractModel):
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0


# ---------------------------------------------------------------------------
# LayoutConfig
# ---------------------------------------------------------------------------

class MarginsMM(ContractModel):
    top: float = Field(default=22.0, ge=0.0)
    right: float = Field(default=20.0, ge=0.0)
    bottom: float = Field(default=22.0, ge=0.0)
    left: float = Field(default=20.0, ge=0.0)


class PageConfig(ContractModel):
    size: Literal["A4", "A5", "B5", "Letter", "custom"] = "A4"
    width_mm: float = Field(default=210.0, ge=20.0, le=1000.0)
    height_mm: float = Field(default=297.0, ge=20.0, le=1000.0)
    orientation: Literal["portrait", "landscape"] = "portrait"
    margins_mm: MarginsMM = Field(default_factory=MarginsMM)
    underlay_fit: Literal["fill", "contain", "custom"] = "fill"
    underlay_width_mm: float | None = Field(default=None, ge=20.0, le=1000.0)
    underlay_height_mm: float | None = Field(default=None, ge=20.0, le=1000.0)
    underlay_offset_x_mm: float = Field(default=0.0, ge=-500.0, le=500.0)
    underlay_offset_y_mm: float = Field(default=0.0, ge=-500.0, le=500.0)


class RuledConfig(ContractModel):
    style: Literal["none", "lines", "grid"] = "none"
    pitch_mm: float = Field(default=9.0, ge=5.0, le=25.0)
    draw: bool = False


class TextConfig(ContractModel):
    # Vertical text runs top to bottom in columns from right to left (reflow mode only).
    writing_direction: Literal["horizontal", "vertical"] = "horizontal"
    font_size_mm: float = Field(default=6.0, ge=1.5, le=40.0)
    char_scale_x: float = Field(default=1.0, ge=0.5, le=2.0)
    char_scale_y: float = Field(default=1.0, ge=0.5, le=2.0)
    line_spacing: float = Field(default=1.5, ge=-2.0, le=8.0)
    line_spacing_mm: float | None = Field(default=None, ge=-20.0, le=80.0)
    lines_per_page: int | None = Field(default=None, ge=1, le=120)
    chars_per_line: int | None = Field(default=None, ge=1, le=200)
    auto_font_size: bool = False
    auto_font_ratio: float = Field(default=0.68, ge=0.35, le=0.98)
    char_spacing: float = Field(default=0.05, ge=-0.3, le=1.5)
    paragraph_spacing_mm: float = Field(default=3.0, ge=-20.0, le=80.0)
    first_line_indent_chars: float = Field(default=2.0, ge=0.0, le=8.0)
    align: Literal["left", "justify", "center", "right"] = "justify"
    ruled: RuledConfig = Field(default_factory=RuledConfig)


class PerturbConfig(ContractModel):
    seed: int = Field(default=42, ge=0, le=4294967295)
    neatness: float = Field(default=0.72, ge=0.0, le=1.0)
    scale_jitter: float = Field(default=0.08, ge=0.0, le=0.3)
    slant_deg: float = Field(default=2.5, ge=0.0, le=8.0)
    baseline_wave_amp_mm: float = Field(default=0.45, ge=0.0, le=1.5)
    baseline_wave_period_mm: float = Field(default=75.0, ge=20.0, le=200.0)
    spacing_jitter: float = Field(default=0.08, ge=0.0, le=0.3)
    rotation_jitter_deg: float = Field(default=1.2, ge=0.0, le=5.0)
    variant_strategy: Literal["random_no_repeat", "round_robin", "lru"] = "random_no_repeat"
    variant_no_repeat_window: int = Field(default=3, ge=1, le=16)


class EmphasisConfig(ContractModel):
    """Which emphasis of the document is written. Italics always are."""

    bold: bool = True
    bold_passes: int = Field(default=2, ge=2, le=4)
    bold_width_mm: float = Field(
        default=0.3, ge=0.05, le=1.5, description="加粗时各遍笔画错开的总宽度"
    )
    underline: bool = True
    dots: bool = True


class PinyinConfig(ContractModel):
    """Pinyin above body text in horizontal reflow; tables, form fields and formulas have none."""

    mode: Literal["off", "marked", "all"] = Field(
        default="off", description="marked：只标文稿中指定了读音的字；all：全部汉字"
    )
    size_ratio: float = Field(default=0.6, ge=0.4, le=1.0, description="拼音高度（四线格总高）与字号之比")
    grid: bool = Field(default=False, description="画出四线三格")


class FormulaConfig(ContractModel):
    scale: float = Field(default=0.95, ge=0.6, le=1.2)
    line_spacing_mm: float = Field(default=-0.8, ge=-8.0, le=8.0)
    inner_row_spacing: float = Field(default=-0.04, ge=-0.35, le=0.50)
    stroke_style: Literal["handwrite"] = "handwrite"


class ChartConfig(ContractModel):
    image_render_mode: ImageRenderMode = "outline"
    contour_threshold: int = Field(default=185, ge=60, le=240)
    hatch_spacing_mm: float = Field(default=1.8, ge=0.8, le=5.0)
    hatch_angle_deg: float = Field(default=45.0, ge=-90.0, le=90.0)
    hatch_style: Literal["parallel", "cross", "zigzag"] = "parallel"
    hand_jitter_mm: float = Field(default=0.25, ge=0.0, le=1.0)
    keep_caption_with_figure: bool = True


class TableConfig(ContractModel):
    draw_borders: bool = True
    border_style: TableBorderStyle = "grid"
    width_ratio: float = Field(default=1.0, ge=0.4, le=1.0)
    cell_padding_mm: float = Field(default=1.4, ge=0.3, le=5.0)
    row_height_scale: float = Field(default=1.0, ge=0.55, le=1.6)
    font_scale: float = Field(default=0.86, ge=0.55, le=1.15)
    align: Literal["left", "center", "right"] = "center"
    hand_jitter_mm: float = Field(default=0.20, ge=0.0, le=1.0)
    keep_caption_with_table: bool = True


class OverlayBlockOverride(ContractModel):
    enabled: bool = True
    nudge_mm: Vec2 = Field(default_factory=Vec2)


class OverlayConfig(ContractModel):
    offset_mm: Vec2 = Field(default_factory=Vec2)
    scale: float = Field(default=1.0, ge=0.5, le=1.5)
    rotation_deg: float = Field(default=0.0, ge=-10.0, le=10.0)
    underlay_opacity: float = Field(default=0.35, ge=0.0, le=1.0)
    blocks: dict[str, OverlayBlockOverride] = Field(default_factory=dict)


class OptimizeConfig(ContractModel):
    travel: Literal["min_time", "greedy_2opt", "none"] = "min_time"
    simplify_tol_mm: float = Field(default=0.08, ge=0.02, le=0.5)
    join_tol_mm: float = Field(default=0.15, ge=0.0, le=1.0)


class FallbackConfig(ContractModel):
    policy: Literal["blank", "builtin_single_line", "skip", "box"] = "blank"


class WritingRegion(ContractModel):
    region_id: str
    name: str = "书写区域"
    role: Literal["field", "body"] = "field"
    field_key: str = ""
    text: str = ""
    page_scope: str = "1"  # "1", "2+", "all", "odd", "even", "2-4", "1,3"
    order: int = 0
    x_mm: float = Field(default=20.0, ge=0.0, le=1000.0)
    y_mm: float = Field(default=20.0, ge=0.0, le=1000.0)
    width_mm: float = Field(default=80.0, ge=4.0, le=1000.0)
    height_mm: float = Field(default=12.0, ge=3.0, le=1000.0)
    font_size_mm: float | None = Field(default=None, ge=1.5, le=40.0)
    line_spacing: float | None = Field(default=None, ge=-2.0, le=8.0)
    line_spacing_mm: float | None = Field(default=None, ge=-20.0, le=80.0)
    lines_per_page: int | None = Field(default=None, ge=1, le=120)
    chars_per_line: int | None = Field(default=None, ge=1, le=200)
    auto_font_size: bool | None = None
    paragraph_spacing_mm: float | None = Field(default=None, ge=-20.0, le=80.0)
    char_spacing: float | None = Field(default=None, ge=-0.3, le=1.5)
    align: Literal["left", "center", "right", "justify"] = "left"
    valign: Literal["top", "middle", "bottom"] = "middle"
    single_line: bool = True
    auto_fit: bool = True
    writer_id: str | None = None
    neatness: float | None = Field(default=None, ge=0.0, le=1.0)
    enabled: bool = True
    pen_id: str | None = None  # wins over the per-content rules of InkConfig
    drawing_id: str | None = None  # a signature or drawing, written in place of the text
    # Printed boxes for one character each: the text is centred in them one by one, row by row
    box_columns: int | None = Field(default=None, ge=1, le=200)
    box_rows: int = Field(default=1, ge=1, le=120)

    @property
    def writes_something(self) -> bool:
        """Whether this is a field with content of its own."""
        return self.enabled and self.role == "field" and bool(self.drawing_id or self.text.strip())


class PageRuleOverride(ContractModel):
    label: str = ""
    background_id: str | None = None
    background_opacity: float = Field(default=0.72, ge=0.0, le=1.0)
    writer_id: str | None = None
    margins_mm: MarginsMM | None = None
    font_size_mm: float | None = Field(default=None, ge=1.5, le=40.0)
    line_spacing: float | None = Field(default=None, ge=-2.0, le=8.0)
    line_spacing_mm: float | None = Field(default=None, ge=-20.0, le=80.0)
    lines_per_page: int | None = Field(default=None, ge=1, le=120)
    chars_per_line: int | None = Field(default=None, ge=1, le=200)
    auto_font_size: bool | None = None
    paragraph_spacing_mm: float | None = Field(default=None, ge=-20.0, le=80.0)
    ruled: RuledConfig | None = None


class PageRulesConfig(ContractModel):
    strategy: Literal["uniform", "first_and_rest", "odd_even", "custom"] = "uniform"
    uniform: PageRuleOverride = Field(default_factory=lambda: PageRuleOverride(label="统一底稿"))
    first_page: PageRuleOverride = Field(default_factory=lambda: PageRuleOverride(label="首页方案 A"))
    rest_pages: PageRuleOverride = Field(default_factory=lambda: PageRuleOverride(label="后续页方案 B"))
    odd_pages: PageRuleOverride = Field(default_factory=lambda: PageRuleOverride(label="奇数页方案 A"))
    even_pages: PageRuleOverride = Field(default_factory=lambda: PageRuleOverride(label="偶数页方案 B"))
    # 1-based page selectors: "1", "2-4", "2+", "default"
    custom_pages: dict[str, PageRuleOverride] = Field(default_factory=dict)


class FormFieldsRequest(ContractModel):
    """The sheet the canvas shows: a page of a document, or else a background."""

    doc_id: str | None = None
    page_index: int = Field(default=0, ge=0)
    background_id: str | None = None
    page: PageConfig = Field(default_factory=PageConfig)


class BackgroundTemplate(ContractModel):
    background_id: str
    name: str
    kind: Literal["builtin", "uploaded"] = "uploaded"
    description: str = ""
    width_mm: float = 210.0
    height_mm: float = 297.0
    image_url: str
    recommended_margins_mm: MarginsMM = Field(default_factory=MarginsMM)
    recommended_ruled_pitch_mm: float | None = None
    created_at: str = ""


class WriterMixEntry(ContractModel):
    """One writer in a probability mix (奎享雕刻 "字体混合" equivalent)."""

    writer_id: str
    weight: float = Field(default=1.0, ge=0.0, le=1000.0)


class InkPen(ContractModel):
    pen_id: str = Field(min_length=1, max_length=40)
    name: str = Field(default="", max_length=20)
    color: str = Field(default="#1A1A1A", pattern=r"^#[0-9A-Fa-f]{6}$")


def _default_pens() -> list[InkPen]:
    return [
        InkPen(pen_id="black", name="黑色", color="#1A1A1A"),
        InkPen(pen_id="red", name="红色", color="#C62828"),
        InkPen(pen_id="blue", name="蓝色", color="#1D4ED8"),
    ]


class InkConfig(ContractModel):
    """Multi-colour writing: which pen draws what. An empty or unknown pen id means the first pen."""

    enabled: bool = False
    pens: list[InkPen] = Field(default_factory=_default_pens, min_length=1, max_length=6)
    text_pen: str = ""
    heading_pen: str = ""
    formula_pen: str = ""
    table_line_pen: str = ""
    chart_pen: str = ""
    caption_pen: str = ""
    ruled_pen: str = ""

    @model_validator(mode="after")
    def _pen_ids_are_unique(self) -> InkConfig:
        ids = [p.pen_id for p in self.pens]
        if len(set(ids)) != len(ids):
            # A plain ValueError could not be put into the JSON of the 422 response.
            raise PydanticCustomError("duplicate_pen_id", "pen_id 不能重复")
        return self


class LayoutConfig(ContractModel):
    preset_id: str | None = None
    mode: Literal["reflow", "overlay"] = "reflow"
    page: PageConfig = Field(default_factory=PageConfig)
    text: TextConfig = Field(default_factory=TextConfig)
    perturb: PerturbConfig = Field(default_factory=PerturbConfig)
    emphasis: EmphasisConfig = Field(default_factory=EmphasisConfig)
    pinyin: PinyinConfig = Field(default_factory=PinyinConfig)
    formula: FormulaConfig = Field(default_factory=FormulaConfig)
    chart: ChartConfig = Field(default_factory=ChartConfig)
    table: TableConfig = Field(default_factory=TableConfig)
    overlay: OverlayConfig = Field(default_factory=OverlayConfig)
    optimize: OptimizeConfig = Field(default_factory=OptimizeConfig)
    fallback: FallbackConfig = Field(default_factory=FallbackConfig)
    page_rules: PageRulesConfig = Field(default_factory=PageRulesConfig)
    regions: list[WritingRegion] = Field(default_factory=list)
    # When non-empty, each character of body text is drawn by a writer picked by
    # weight (only applies where no page/region writer override is set).
    writer_mix: list[WriterMixEntry] = Field(default_factory=list)
    ink: InkConfig = Field(default_factory=InkConfig)


class LayoutPreset(ContractModel):
    preset_id: str
    name: str
    category: Literal["homework", "notes", "letter", "overlay", "draft"] = "homework"
    description: str
    tags: list[str] = Field(default_factory=list)
    config: LayoutConfig


# ---------------------------------------------------------------------------
# MachineProfile
# ---------------------------------------------------------------------------

class BrushConfig(ContractModel):
    """Thick and thin strokes for a soft nib (stepper Z only): how the pen height changes in a stroke."""

    enabled: bool = False
    start_lift_mm: float = Field(default=0.3, ge=0.0, le=5.0)  # higher than "down" where a stroke starts
    end_lift_mm: float = Field(default=0.6, ge=0.0, le=5.0)  # ... and where it ends
    turn_press_mm: float = Field(default=0.15, ge=0.0, le=1.0)  # deeper than "down" at sharp turns
    ramp_mm: float = Field(default=1.5, ge=0.3, le=10.0)  # distance over which each change happens


class PenConfig(ContractModel):
    """Pen actuator.

    * ``servo``  – custom spindle commands (default ``M5`` up / ``M3 S90`` down)
    * ``z``      – stepper Z axis (``G0 Z<up>`` / ``G1 Z<down> F<z_feed>``)
    * ``laser``  – laser/PWM tool (``M5`` off / ``M3 S<laser_power>`` on)

    Timing follows the usual writing-machine convention: ``dwell_ms`` lets the
    actuator settle after every up/down move, ``down_delay_ms`` pauses after the
    pen touches the paper (ink start) and ``up_delay_ms`` pauses before lifting.
    """

    mode: Literal["servo", "z", "laser"] = "servo"
    servo_up: str = "M5"
    servo_down: str = "M3 S90"
    dwell_ms: int = Field(default=120, ge=0, le=2000)
    down_delay_ms: int = Field(default=0, ge=0, le=5000)
    up_delay_ms: int = Field(default=0, ge=0, le=5000)
    z_up_mm: float = 4.0
    z_down_mm: float = 0.0
    z_feed: float = 1200.0
    laser_power: int = Field(default=1000, ge=0, le=100000)
    brush: BrushConfig = Field(default_factory=BrushConfig)


class PenOffset(ContractModel):
    """How far right of and below its place a pen writes (mm), seen on the finished paper."""

    x: float = Field(default=0.0, ge=-10.0, le=10.0)
    y: float = Field(default=0.0, ge=-10.0, le=10.0)


class MachineMacro(ContractModel):
    name: str = Field(default="宏", max_length=24)
    gcode: str = Field(default="", max_length=2000)  # newline or ';' separated


class MachineProfile(ContractModel):
    """Physical machine description.

    Coordinate model (see ``inkcraft.machine.geometry``): layouts are produced in
    *page space* (mm, origin at the paper's top-left corner, +y towards the bottom
    of the paper).  ``origin`` names the paper corner that coincides with the GRBL
    work zero; ``x_axis`` / ``y_axis`` give the paper direction in which the
    machine's +X / +Y move.  ``"auto"`` keeps the legacy behaviour where all work
    coordinates stay positive.  Example: 奎享雕刻-style "左上" machines use
    ``origin="top_left", y_axis="up"`` (writing down the page = negative Y).
    ``rotation_deg`` rotates the drawing about the page centre (paper skew).
    """

    profile_id: str = "corexy_servo_a4"
    name: str = "CoreXY A4 舵机写字机 (GRBL 1.1)"
    port: str = "auto"  # "auto" = detect a USB-serial adapter (CH340/CP210x/FTDI...)
    baud: int = 115200
    pen: PenConfig = Field(default_factory=PenConfig)
    workspace_mm: Vec2 = Field(default_factory=lambda: Vec2(x=220.0, y=310.0))
    pen_change_pos_mm: Vec2 = Field(default_factory=lambda: Vec2(x=10.0, y=10.0))
    paper_change_pos_mm: Vec2 = Field(default_factory=lambda: Vec2(x=0.0, y=0.0))
    origin: Literal["top_left", "top_right", "bottom_left", "bottom_right"] = "top_left"
    x_axis: Literal["auto", "right", "left"] = "auto"
    y_axis: Literal["auto", "down", "up"] = "auto"
    swap_xy: bool = False
    invert_x: bool = False  # legacy: mirror page horizontally
    invert_y: bool = False  # legacy: mirror page vertically
    offset_mm: Vec2 = Field(default_factory=Vec2)  # page-space shift applied before mapping
    rotation_deg: float = Field(default=0.0, ge=-180.0, le=180.0)
    feed_draw: float = 2400.0
    feed_travel: float = 5000.0
    jog_feed: float = 3000.0
    z_jog_step_mm: float = Field(default=1.0, gt=0.0, le=50.0)
    status_hz: float = 10.0
    rx_buffer: int = 128
    # "char_count": GRBL character-counting streaming (fast, default)
    # "line": send one line and wait for `ok` (单步模式, for flaky/old controllers)
    stream_mode: Literal["char_count", "line"] = "char_count"
    auto_zero_on_start: bool = False  # G92 X0 Y0 at the current pen position before a job
    sleep_after_job: bool = False  # `$SLP` once the last page is finished
    legacy_grbl: bool = False  # force GRBL 0.9 behaviour (auto-detected from the banner)
    start_gcode: str = ""  # extra lines after the preamble (newline or ';' separated)
    end_gcode: str = ""  # extra lines before parking
    macros: list[MachineMacro] = Field(default_factory=list, max_length=8)
    grbl_expected: dict[str, float] = Field(default_factory=dict)  # "$100": 80.0 ...
    # Firmware steps before the last size calibration, so that it can be undone.
    previous_steps: dict[str, float] = Field(default_factory=dict)
    # Keyed by InkPen.pen_id, all measured against the same pen; a pen left out counts as 0.
    pen_offsets_mm: dict[str, PenOffset] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Paths / Layout Output
# ---------------------------------------------------------------------------

class StrokeItem(ContractModel):
    id: int
    block_id: str = ""
    kind: StrokeKind = "text"
    reversible: bool = False
    pts: list[float]  # flat [x0, y0, x1, y1, ...] in mm
    pen: int = 0  # index into LayoutConfig.ink.pens
    flipped: bool = False  # drawn from its end to its start, to save time


class PageStats(ContractModel):
    draw_mm: float = 0.0
    travel_mm: float = 0.0
    stroke_count: int = 0
    est_s: float = 0.0


class FallbackGlyphInfo(ContractModel):
    char: str
    count: int


class MissingGlyphBox(ContractModel):
    id: str = ""
    char: str
    unicode_hex: str = ""
    page_index: int = 0
    block_id: str = ""
    bbox_mm: BoxMM  # page mm
    context: str = ""
    source: Literal["text", "formula", "table", "region", "chart"] = "text"
    policy: Literal["blank", "builtin_single_line", "skip", "box"] = "blank"


class PlacedBlockBox(ContractModel):
    block_id: str
    block_type: str
    page_index: int
    bbox_mm: BoxMM
    label: str = ""
    latex: str | None = None
    inline_index: int | None = None
    placement: Literal["inline", "float"] | None = None
    render_mode: str | None = None


class ComposedPage(ContractModel):
    page_index: int
    width_mm: float
    height_mm: float
    bbox: BoxMM = Field(default_factory=lambda: [0.0, 0.0, 0.0, 0.0])
    strokes: list[StrokeItem] = Field(default_factory=list)
    stats: PageStats = Field(default_factory=PageStats)
    fallback_glyphs: list[FallbackGlyphInfo] = Field(default_factory=list)
    missing_glyphs: list[MissingGlyphBox] = Field(default_factory=list)
    applied_rule_label: str = ""
    background_id: str | None = None
    background_opacity: float = 0.72
    writer_id: str | None = None
    placed_blocks: list[PlacedBlockBox] = Field(default_factory=list)


class PagePenRun(ContractModel):
    """Consecutive strokes of a page drawn with one pen, in writing order."""

    pen: int
    strokes: int


class LayoutPageSummary(ContractModel):
    page_index: int
    width_mm: float
    height_mm: float
    bbox: BoxMM
    stats: PageStats
    fallback_glyphs: list[FallbackGlyphInfo] = Field(default_factory=list)
    missing_glyphs: list[MissingGlyphBox] = Field(default_factory=list)
    applied_rule_label: str = ""
    background_id: str | None = None
    background_opacity: float = 0.72
    writer_id: str | None = None
    placed_blocks: list[PlacedBlockBox] = Field(default_factory=list)
    pen_runs: list[PagePenRun] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# REST Request / Response Payloads
# ---------------------------------------------------------------------------

class ActiveWriterRequest(ContractModel):
    writer_id: str


class CreateTextDocumentRequest(ContractModel):
    title: str = "手写文稿"
    text: str
    title_as_heading: bool = Field(
        default=True, description="Also write the title as a heading if the text does not start with one."
    )


class RenameDocumentRequest(ContractModel):
    filename: str = Field(min_length=1, max_length=200)


class CommitImportProjectSpec(ContractModel):
    title: str = Field(min_length=1, max_length=200)
    page_indices: list[int] = Field(min_length=1)
    crop_rects_mm: dict[str, BoxMM] = Field(default_factory=dict)
    exclude_header_footer: bool = False


class CommitImportRequest(ContractModel):
    mode_hint: Literal["reflow", "overlay"] = "reflow"
    projects: list[CommitImportProjectSpec] = Field(min_length=1, max_length=24)


class UpdateDocumentMarkdownRequest(ContractModel):
    markdown: str


class UpdateDocumentBlocksRequest(ContractModel):
    blocks: list[dict[str, Any]]


class SetPinyinRequest(ContractModel):
    block_id: str
    inline_index: int = Field(ge=0)
    char_index: int = Field(ge=0)
    char: str = Field(min_length=1, max_length=2, description="该位置现在的字，与文稿不符时拒绝修改")
    pinyin: str | None = Field(
        default=None, max_length=12, description="读音，如 háng 或 hang2；null 恢复自动注音"
    )


class PatchDocumentBlockRequest(ContractModel):
    type: str | None = None
    level: int | None = Field(default=None, ge=1, le=6)
    page_index: int | None = Field(default=None, ge=0)
    inlines: list[dict[str, Any]] | None = None
    latex: str | None = None
    table: dict[str, Any] | None = None
    table_border_style: Literal["inherit", "grid", "compact", "three_line", "horizontal", "dashed", "minimal", "none"] | None = None
    table_width_ratio: float | None = Field(default=None, ge=0.4, le=1.0)
    table_align: Literal["left", "center", "right"] | None = None
    alt_text: str | None = None
    image_render_mode: Literal["inherit", "major_outline", "outline", "hatch", "crosshatch", "sketch", "skip"] | None = None
    placement: Literal["inline", "float"] | None = None
    image_align: Literal["left", "center", "right"] | None = None
    image_width_mm: float | None = Field(default=None, ge=5.0, le=500.0)
    image_height_mm: float | None = Field(default=None, ge=5.0, le=500.0)
    float_box_mm: BoxMM | None = None


class ApplyImageStyleRequest(ContractModel):
    image_render_mode: Literal["inherit", "major_outline", "outline", "hatch", "crosshatch", "sketch", "skip"]


class MathPreviewRequest(ContractModel):
    latex: str
    writer_id: str | None = None
    font_size_mm: float = Field(default=7.5, ge=2.0, le=30.0)
    formula_scale: float = Field(default=0.95, ge=0.6, le=1.4)
    inner_row_spacing: float = Field(default=-0.04, ge=-0.35, le=0.5)
    display: bool = True


class CreateLayoutRequest(ContractModel):
    doc_id: str | None = None
    writer_id: str | None = None
    config: LayoutConfig = Field(default_factory=LayoutConfig)


class StorageSettings(ContractModel):
    # Remove old layouts by itself; what is kept is not a setting
    auto_clean_layouts: bool


class BatchRecordInput(ContractModel):
    """One sheet (or set of sheets) to fill in: a row of the name list."""

    # Row number in the spreadsheet, to point at when something is wrong
    row: int = Field(ge=1)
    label: str = Field(max_length=2000)
    # Text by region_id
    texts: dict[str, str]


class CreateBatchLayoutRequest(ContractModel):
    doc_id: str | None = None
    writer_id: str | None = None
    config: LayoutConfig = Field(default_factory=LayoutConfig)
    source_name: str = Field(min_length=1, max_length=300)
    # Column name by region_id
    columns: dict[str, str] = Field(min_length=1)
    records: list[BatchRecordInput] = Field(min_length=1, max_length=500)


class BatchIssue(ContractModel):
    region_id: str
    column: str
    kind: Literal["empty", "missing_glyph", "overflow", "shrunk"]
    message: str


class BatchRecord(BatchRecordInput):
    # Pages of the layout that hold this record; null when there is nothing to write
    first_page: int | None
    page_count: int
    issues: list[BatchIssue]


class BatchInfo(ContractModel):
    """How the pages of a layout made from a name list belong to its rows."""

    source_name: str
    columns: dict[str, str]
    records: list[BatchRecord]
    # For each page of the layout, the page of the template it fills in
    template_pages: list[int]


class UpdateSettings(ContractModel):
    """Where new versions come from and what happens when there is one."""

    check_enabled: bool = True
    auto_install: bool = True
    # GitHub repository whose releases are offered; the website only has those of the official one
    repo: str = Field(
        default="muyangplus/inkcraft", max_length=140, pattern=r"^[A-Za-z0-9-]+/[A-Za-z0-9_-][A-Za-z0-9_.-]*$"
    )
    include_prerelease: bool = False
    # Where the package is downloaded. auto: whichever line is fastest, of the website, GitHub and its
    # mirrors; site: the project's website only; github: as download_mirror says
    download_source: Literal["auto", "site", "github"] = "auto"
    # auto: directly or through a mirror, whichever is fastest; direct: no mirror; or the code of a mirror
    download_mirror: str = Field(default="auto", max_length=80, pattern=r"^[a-z0-9][a-z0-9.-]*$")
    # A mirror entered by hand, used instead of the two above; empty: none
    mirror_url: str = Field(default="", max_length=200)
    # HTTP proxy for checking and downloading; empty: the proxy of the system, if any
    proxy_url: str = Field(default="", max_length=200)
    # Open the release notes once after an update
    show_notes: bool = True


class AiSettingsRequest(ContractModel):
    """Which language model writes, and where it is reached."""

    protocol: Literal["openai", "anthropic"]
    base_url: str = Field(min_length=1, max_length=300)
    model: str = Field(min_length=1, max_length=200)
    # Includes the reasoning of models that think first
    max_output_tokens: int = Field(ge=256, le=65536)
    # Only sent to store a new key; leave it out to keep the stored one
    api_key: SecretStr | None = Field(default=None, max_length=1000, json_schema_extra={"writeOnly": True})


class AiConsentRequest(ContractModel):
    accepted: bool
    # The address shown to the user; refused if it is no longer the one in the settings
    request_url: str = Field(max_length=400)


class AiGenerateRequest(ContractModel):
    action: Literal["draft", "rewrite", "polish", "expand", "shorten", "continue", "proofread", "custom"]
    # The part of the manuscript to work on; empty for a draft
    text: str = Field(default="", max_length=200_000)
    instruction: str = Field(default="", max_length=20_000)
    # What the user sees next to the button; refused if the settings have changed since
    request_url: str = Field(max_length=400)
    model: str = Field(max_length=200)


# ---------------------------------------------------------------------------
# Settings backup
# ---------------------------------------------------------------------------

BACKUP_FORMAT = "inkcraft-settings"
# Raise it only when older versions would misread the file; new optional fields do not need it
BACKUP_FORMAT_VERSION = 1


class BrowserPreset(ContractModel):
    """A template saved with 「保存当前」; the browser keeps these, not the server."""

    preset_id: str
    name: str
    description: str = ""
    created_at: str = ""
    config: LayoutConfig


class SettingsBackup(ContractModel):
    """The backup file. ``preferences`` belong to the browser, which checks them itself."""

    format: Literal["inkcraft-settings"]
    format_version: int
    app_version: str = Field(default="", max_length=64)
    created_at: str = Field(default="", max_length=64)
    active_profile_id: str | None = None
    machine_profiles: list[MachineProfile] = Field(default_factory=list, max_length=200)
    layout_presets: list[LayoutPreset] = Field(default_factory=list, max_length=500)
    custom_presets: list[BrowserPreset] = Field(default_factory=list, max_length=500)
    preferences: dict[str, Any] = Field(default_factory=dict, max_length=50)
    auto_clean_layouts: bool | None = None  # None: made before there was such a switch


class BackupExportRequest(ContractModel):
    """What only the browser has. Templates are checked one by one, to name the damaged one."""

    custom_presets: list[dict[str, Any]] = Field(default_factory=list)
    preferences: dict[str, Any] = Field(default_factory=dict)


class BackupPreviewRequest(ContractModel):
    content: str  # the file as text
    custom_presets: list[dict[str, Any]] = Field(default_factory=list)  # stored in this browser


class BackupImportRequest(BackupPreviewRequest):
    # By item key of the preview; every conflict needs one
    choices: dict[str, Literal["overwrite", "keep_both", "skip"]] = Field(default_factory=dict)
    use_active_profile: bool = False
    use_auto_clean_layouts: bool = False


class CreateHandoffRequest(ContractModel):
    layout_id: str
    note: str = Field(default="", max_length=200)


class MachineConnectRequest(ContractModel):
    port: str = "MOCK"  # "auto" picks the best USB-serial port
    baud: int = 115200
    profile_id: str = "corexy_servo_a4"
    mock: bool = True


class JogRequest(ContractModel):
    dx: float = 0.0
    dy: float = 0.0
    dz: float = 0.0  # stepper-Z pen height jog (mm, machine Z)
    feed: float = 3000.0


class GrblSettingsWriteRequest(ContractModel):
    """Firmware parameters to write, e.g. ``{"$100": 80, "$32": 0}``."""

    settings: dict[str, float]


class ZeroRequest(ContractModel):
    axes: list[Literal["X", "Y", "Z"]] = Field(default_factory=lambda: ["X", "Y"])


class PenRequest(ContractModel):
    state: Literal["up", "down"]
    override_cmd: str | None = Field(default=None, max_length=64)
    override_z_mm: float | None = Field(default=None, ge=-30.0, le=50.0)
    override_z_feed: float | None = Field(default=None, ge=60.0, le=10000.0)


class MoveToRequest(ContractModel):
    x: float = 0.0
    y: float = 0.0
    feed: float | None = Field(default=None, ge=60.0, le=20000.0)
    pen_up: bool = True
    space: Literal["machine", "page"] = "machine"


# Strokes of a page to write on their own, counted as in the page's f32 paths: only those with at
# least two points have a number.
StrokeSelection = Annotated[list[Annotated[int, Field(ge=0)]], Field(min_length=1)]


class MoveToStartRequest(ContractModel):
    layout_id: str
    page_index: int = Field(default=0, ge=0)
    # Counted within the selection of the interrupted job, if it has one
    stroke_index: int | None = Field(default=None, ge=0)
    selection: StrokeSelection | None = None


class RawCommandRequest(ContractModel):
    command: str = Field(min_length=1, max_length=120)


class FrameCheckRequest(ContractModel):
    layout_id: str
    page_index: int = 0
    # Follow the outline of these strokes instead of the whole page
    selection: StrokeSelection | None = None


class DrawSizeLinesRequest(ContractModel):
    """Lengths default to the longest round value that fits; the paper starts at the work zero."""

    horizontal_mm: float | None = Field(default=None, ge=50.0, le=2000.0)
    vertical_mm: float | None = Field(default=None, ge=50.0, le=2000.0)
    paper_width_mm: float = Field(default=210.0, ge=50.0, le=2000.0)
    paper_height_mm: float = Field(default=297.0, ge=50.0, le=2000.0)


class SizeMeasurementRequest(ContractModel):
    """Ruler readings of the lines drawn last; a direction left out keeps its steps."""

    horizontal_mm: float | None = Field(default=None, gt=0.0, le=5000.0)
    vertical_mm: float | None = Field(default=None, gt=0.0, le=5000.0)


class DrawPenTrialRequest(ContractModel):
    level_step: float | None = Field(default=None, gt=0.0)


class ApplyPenTrialRequest(ContractModel):
    """The best cell of the grid drawn last (0-based row and column)."""

    level_index: int = Field(ge=0)
    feed_index: int = Field(ge=0)


class DrawNibScalesRequest(ContractModel):
    """Pens of the layout in use. The first one draws the scales the others are read off on."""

    pen_ids: list[str] = Field(min_length=2, max_length=6)


class DrawNibCrossRequest(ContractModel):
    pen_id: str
    # Draw into the second row, with the stored offset of this pen compensated.
    check: bool = False


class SaveNibOffsetsRequest(ContractModel):
    """Readings in mm against ``reference_pen_id``, by pen id."""

    reference_pen_id: str = Field(min_length=1, max_length=40)
    offsets: dict[str, PenOffset] = Field(min_length=1, max_length=6)


class DrawBrushTrialRequest(ContractModel):
    """Settings to try; they are not saved."""

    brush: BrushConfig


class ApplyBrushTrialRequest(ContractModel):
    level_index: int = Field(ge=0)


class AlignmentMarkRequest(ContractModel):
    """A point of the page (mm, from its top-left corner) the pen has been moved onto."""

    x_mm: float
    y_mm: float
    page_width_mm: float = Field(ge=50.0, le=2000.0)
    page_height_mm: float = Field(ge=50.0, le=2000.0)


class CreateJobRequest(ContractModel):
    layout_id: str
    page_indices: list[int] | None = None
    start_page_index: int = 0
    # Write all odd-numbered pages, turn the stack over, then write the even-numbered ones.
    duplex: bool = False
    # Write only these strokes; `page_indices` must then name a single page.
    selection: StrokeSelection | None = None


class AddQueueItemRequest(ContractModel):
    layout_id: str
    page_indices: list[int] = Field(min_length=1)
    duplex: bool = False


class ReorderQueueRequest(ContractModel):
    """All waiting items, in the new order."""

    item_ids: list[str]


class RecoverJobRequest(ContractModel):
    """Where to continue an interrupted job; omitted fields use the saved breakpoint."""

    page_index: int | None = Field(default=None, ge=0)
    stroke_index: int | None = Field(default=None, ge=0)


class PaperReadyRequest(ContractModel):
    page_index: int


class WsEnvelope(ContractModel):
    v: int = 1
    type: str
    seq: int
    ts: int
    data: dict[str, Any]
