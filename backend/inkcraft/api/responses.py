"""Contract v1 REST response bodies, published through OpenAPI for the generated frontend types.

Routes list these under ``responses=`` instead of ``response_model=``: a wrong description must never
turn a machine command such as E-Stop into a 500. The test suite checks every JSON response it
receives against the documented model instead (see ``tests/conftest.py``).

A field with a default may be missing from the body.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from hwfont_sdk.schema import HwFontMeta, VariantSource
from inkcraft.api.schemas import (
    BackgroundTemplate,
    BatchInfo,
    BoxMM,
    BrushConfig,
    ImageRenderMode,
    JobState,
    LayoutConfig,
    LayoutPageSummary,
    LayoutPreset,
    MachineProfile,
    MachineState,
    PageStats,
    StrokeItem,
    TaskKind,
    TaskState,
    SettingsBackup,
    UpdateSettings,
    Vec2,
    Vec3,
)
from inkcraft.core.write_queue import QueueStatus
from inkcraft.core.document_history import DiffPart, DocumentVersion, DocumentVersions
from inkcraft.docparse.docir import DocBlock, DocSource


# ---------------------------------------------------------------------------
# Errors, system, and tasks
# ---------------------------------------------------------------------------

class ApiErrorBody(BaseModel):
    code: str
    message: str
    details: dict[str, Any] | None


class ApiErrorEnvelope(BaseModel):
    error: ApiErrorBody


class GpuInfo(BaseModel):
    available: bool
    name: str | None
    vram_free_mb: int | None


class HealthResponse(BaseModel):
    status: str
    version: str
    contract_version: int
    gpu: GpuInfo
    os: str
    python: str


class UsageResponse(BaseModel):
    has_data: bool


class TaskStatus(BaseModel):
    task_id: str
    kind: TaskKind
    state: TaskState
    stage: str
    pct: float
    message: str
    page: int | None = None
    page_count: int | None = None
    result: dict[str, Any] | None = None
    error: str | None = None


class DeletedResponse(BaseModel):
    deleted: bool


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

class LayoutStorageResponse(BaseModel):
    auto_clean_layouts: bool
    # So many of the most recently used layouts always stay
    keep_recent: int
    # What a cleanup would remove now
    cleanable_count: int
    cleanable_bytes: int
    # Nothing is removed during a job
    writing: bool


class LayoutCleanupResponse(BaseModel):
    cleaned: int
    # Layouts of which some files could not be deleted; tried again next time
    failed: int
    freed_bytes: int
    # Writing started before it was done
    interrupted: bool
    status: LayoutStorageResponse


# ---------------------------------------------------------------------------
# Writers
# ---------------------------------------------------------------------------

class WritersListResponse(BaseModel):
    active_writer_id: str | None
    writers: list[HwFontMeta]


class WriterResponse(BaseModel):
    writer: HwFontMeta


class ActiveWriterResponse(BaseModel):
    writer: HwFontMeta | None


class SetActiveWriterResponse(BaseModel):
    active_writer_id: str


class GlyphVariantInfo(BaseModel):
    variant_id: int
    variant_no: int
    source: VariantSource
    quality: float
    weight: float
    advance: int
    bbox: BoxMM  # glyph units (0..1000), not mm
    strokes: list[list[int]]  # each stroke is flat [x0, y0, x1, y1, ...] in 0..1000
    edited: bool = Field(description="手动微调过，可恢复到第一次修改前")
    revision: str = Field(description="内容标识，保存微调时用来发现别处的改动")


class GlyphVariantsResponse(BaseModel):
    char: str
    codepoint: int
    auto_generated: bool = Field(description="由标准笔顺自动生成，不是手写的")
    variants: list[GlyphVariantInfo]


class GlyphListItem(BaseModel):
    char: str
    auto_generated: bool
    edited: bool = Field(description="至少有一个异形微调过")
    variant_count: int
    strokes: list[list[int]] = Field(description="第一个异形，格式同 GlyphVariantInfo.strokes")


class GlyphListResponse(BaseModel):
    writer_id: str
    total: int = Field(description="符合条件的字数")
    auto_generated_total: int
    edited_total: int
    glyphs: list[GlyphListItem]


class GlyphTemplateResponse(BaseModel):
    char: str
    strokes: list[list[int]] = Field(description="标准笔顺，格式同 GlyphVariantInfo.strokes；没有时为空")


class SavedVariantResponse(BaseModel):
    writer_id: str
    char: str
    variant: GlyphVariantInfo
    recognized: bool | None = Field(description="识字检查能否认出；没有检查时为 null")


class EditableCopyResponse(BaseModel):
    writer_id: str
    writer_name: str


class MissingCharInfo(BaseModel):
    char: str
    count: int
    fallback_available: bool


class WriterCoverageResponse(BaseModel):
    total_chars: int
    unique_chars: int
    covered: int
    missing: list[MissingCharInfo]


# ---------------------------------------------------------------------------
# Font builder
# ---------------------------------------------------------------------------

FontBuilderModeId = Literal["local_gpu", "local_cpu", "colab_cloud"]


class FontBuilderModeInfo(BaseModel):
    id: FontBuilderModeId
    available: bool
    label: str
    description: str


class FontBuilderCapabilities(BaseModel):
    cuda_available: bool
    gpu_name: str | None
    vram_mb: int | None
    torch_available: bool
    cv2_available: bool
    ocr_available: bool
    stroke_data_ready: bool
    recommended_mode: FontBuilderModeId
    modes: list[FontBuilderModeInfo]


class GenerateSheetResponse(BaseModel):
    sheet_id: str
    page_count: int
    char_count: int
    pdf_url: str
    manifest_url: str


class StrokeDataResponse(BaseModel):
    ready: bool
    task_id: str | None = Field(description="下载任务；数据已就绪时为 null")


class FontBuildResponse(BaseModel):
    task_id: str
    engine_selected: Literal["local_gpu", "local_cpu"]


class MissingInLayout(BaseModel):
    char: str
    count: int
    sources: list[Literal["text", "formula", "table", "region", "chart"]]


class MissingInLayoutResponse(BaseModel):
    writer_id: str
    missing: list[MissingInLayout]


class SupplementSheet(BaseModel):
    sheet_id: str
    code: str = Field(description="印在采集表页眉上的编号")
    writer_id: str = Field(description="生成采集表时选择的书写者")
    writer_name: str
    target_writer_id: str | None = Field(description="补写会并入的书写者；会新建书写者或书写者已删除时为 null")
    creates_writer: bool = Field(description="演示字库不可修改，补写会另存为新书写者")
    writer_available: bool
    chars: list[str]
    remaining: list[str] = Field(description="字库里仍然没有的字")
    repeats: int
    page_count: int
    created_at: str
    pdf_url: str


class SupplementMerge(BaseModel):
    merge_id: str
    kind: Literal["scan", "autofill"] = Field(description="手写补写，或自动补缺字")
    writer_id: str
    writer_name: str
    added: list[str]
    created_at: str
    created_writer: bool = Field(description="这次补写新建了该书写者，恢复时会移除它")


class SupplementOverview(BaseModel):
    sheets: list[SupplementSheet]
    restorable: list[SupplementMerge]


class CreateSupplementSheetResponse(BaseModel):
    sheet: SupplementSheet
    skipped: list[str] = Field(description="字库里已有、未放进采集表的字")


class SupplementScanPagesResponse(BaseModel):
    pages: list[int | None] = Field(description="各文件对应的页码（从 0 起），与上传顺序一致；认不出或不是图片时为 null")


class SupplementTaskResponse(BaseModel):
    task_id: str


class RestoreSupplementResponse(BaseModel):
    writer_id: str = Field(description="恢复后应使用的书写者")
    removed_writer: bool


class HandwritingSummary(BaseModel):
    session_id: str
    name: str
    writer_id: str | None = Field(description="写进的字库；还没有建成，或已被删除时为 null")
    writer_name: str | None
    char_count: int
    written_count: int
    created_at: str


class HandwritingListResponse(BaseModel):
    sessions: list[HandwritingSummary]


class HandwritingSession(BaseModel):
    session_id: str
    name: str = Field(description="开始录字时的字库名称")
    writer_id: str | None = Field(description="写进的字库；还没有建成，或已被删除时为 null")
    writer_name: str | None
    chars: list[str]
    repeats: int
    written: dict[str, int] = Field(description="已写的字及遍数")
    in_font: list[str] = Field(description="字库里已有、不会再加入的字")
    baseline_y: int
    created_at: str


class HandwritingSessionResponse(BaseModel):
    session: HandwritingSession


class HandwritingSamplesResponse(BaseModel):
    char: str
    samples: list[list[list[int]]]


class HandwritingCheck(BaseModel):
    problem: str | None = Field(description="不能写进字库的原因")
    recognized: bool | None = Field(description="识字检查是否认得出；没有安装识字组件或不支持这个字时为 null")


class SavedHandwritingResponse(BaseModel):
    char: str
    checks: list[HandwritingCheck] = Field(description="与提交的各遍一一对应")


class HandwritingTaskResponse(BaseModel):
    task_id: str


class DrawingInfo(BaseModel):
    drawing_id: str
    name: str
    source: Literal["drawn", "svg"]
    width: float = Field(description="长边为 1000，另一边按比例")
    height: float
    strokes: list[list[float]] = Field(description="每笔为 [x0, y0, x1, y1, ...]")
    created_at: str


class DrawingListResponse(BaseModel):
    drawings: list[DrawingInfo]


class DrawingResponse(BaseModel):
    drawing: DrawingInfo


class ImportedDrawingResponse(BaseModel):
    drawing: DrawingInfo
    filled_shapes: int = Field(description="只有填充、没有描边的图形数；只写出它们的轮廓")
    skipped_texts: int = Field(description="没有导入的文字数")


class AutofillOptions(BaseModel):
    writer_id: str
    target_writer_id: str | None = Field(description="新字会加入的书写者；演示字库还没有副本时为 null")
    common_missing: str = Field(description="字库缺少的 GB2312 一级常用字")
    auto_generated_total: int
    stroke_data_ready: bool
    ocr_available: bool


class AutofillTaskResponse(BaseModel):
    task_id: str


class AutofillTraining(BaseModel):
    basis: Literal["handwriting", "font", "none"] = Field(
        description="学习对象：手写或手动调整过的字形；字库的其他字形；可用的字不足，没有学习"
    )
    learned: bool = Field(description="为 false 时，新字是标准笔顺加自然变化，不带书写者的笔迹")
    usable_chars: int
    minimum: int
    template_error_u: float = Field(description="标准笔顺与预留字的平均误差（字框为 1000）")
    model_error_u: float = Field(description="学习后与预留字的平均误差")
    improvement_pct: float


class AutofillCharReport(BaseModel):
    char: str
    status: Literal["generated", "exists", "no_template", "not_hanzi", "qc_failed", "ocr_failed"]
    variants: int
    detail: str


class AutofillExample(BaseModel):
    char: str
    strokes: list[list[int]]


class AutofillGlyph(BaseModel):
    char: str
    variants: list[list[list[int]]] = Field(description="各异形的笔画，格式同 GlyphVariantInfo.strokes")


class AutofillPreview(BaseModel):
    preview_id: str
    writer_id: str
    stale: bool = Field(description="字库在生成预览后有改动，须重新生成")
    training: AutofillTraining
    ocr_checked: bool
    generated_total: int
    not_generated: list[AutofillCharReport]
    examples: list[AutofillExample] = Field(description="字库里原有的字，供对比")
    glyphs: list[AutofillGlyph]


# ---------------------------------------------------------------------------
# Copybooks
# ---------------------------------------------------------------------------

class CopybookMissing(BaseModel):
    char: str
    count: int = Field(description="留空的处数；逐字练习中每字算一处")


class CopybookPreviewResponse(BaseModel):
    page_index: int
    page_count: int
    cols: int
    rows: int
    missing: list[CopybookMissing] = Field(description="字库没有的字，对应的格子留空")
    image: str = Field(description="PNG 图片的 data URL")


class CopybookLayoutResponse(BaseModel):
    layout_id: str
    page_count: int


# ---------------------------------------------------------------------------
# Backgrounds
# ---------------------------------------------------------------------------

class BackgroundsResponse(BaseModel):
    backgrounds: list[BackgroundTemplate]


class BackgroundResponse(BaseModel):
    background: BackgroundTemplate


class FormFieldRegion(BaseModel):
    """The settings of a ``WritingRegion`` that suit the blank; all others keep their defaults."""

    x_mm: float
    y_mm: float
    width_mm: float
    height_mm: float
    single_line: bool
    align: Literal["left", "center"]
    valign: Literal["top", "middle", "bottom"]
    lines_per_page: int | None
    paragraph_spacing_mm: float | None
    box_columns: int | None
    box_rows: int


class FormFieldItem(BaseModel):
    kind: Literal["cell", "grid", "line", "lines"]
    name: str
    rows: int
    columns: int
    region: FormFieldRegion


class FormFieldsResponse(BaseModel):
    fields: list[FormFieldItem]
    skew_deg: float
    truncated: bool
    has_text: bool


class DeletedBackgroundResponse(DeletedResponse):
    background_id: str


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------

class DocumentPageInfo(BaseModel):
    page_index: int
    width_mm: float
    height_mm: float
    image: str | None = None


class DocumentDetail(BaseModel):
    doc_id: str
    is_builtin: bool = False
    source: DocSource
    page_count: int
    pages: list[DocumentPageInfo]
    status: str


class DocumentListItem(DocumentDetail):
    filename: str
    file_type: str
    created_at: str


class DocumentsResponse(BaseModel):
    documents: list[DocumentListItem]


class DocumentTaskResponse(BaseModel):
    doc_id: str
    task_id: str


class RenamedDocumentResponse(BaseModel):
    doc_id: str
    filename: str


class DeletedDocumentResponse(DeletedResponse):
    doc_id: str


class DocumentBlocksResponse(BaseModel):
    doc_id: str
    blocks: list[DocBlock]


class DocumentMarkdownResponse(BaseModel):
    doc_id: str
    sha256: str
    markdown: str


class DocumentEditResponse(DocumentMarkdownResponse):
    blocks: list[DocBlock]


class PinyinChar(BaseModel):
    char: str = Field(description="一个字；公式为「公式」，换行为换行符")
    inline_index: int
    char_index: int
    pinyin: str = ""
    options: list[str] = Field(default_factory=list, description="全部读音，含少见的；只有一个时为空")
    polyphonic: bool = Field(default=False, description="有两个以上常见读音，值得核对")
    fixed: bool = Field(default=False, description="读音由用户指定")


class PinyinBlock(BaseModel):
    block_id: str
    chars: list[PinyinChar]


class DocumentPinyinResponse(BaseModel):
    doc_id: str
    sha256: str
    blocks: list[PinyinBlock]


class DocumentBlockEditResponse(DocumentMarkdownResponse):
    block: DocBlock


class DocumentVersionsResponse(DocumentVersions):
    doc_id: str


class DocumentVersionResponse(DocumentVersion):
    doc_id: str
    diff: list[DiffPart] = Field(description="From the present text to that of the version")


class DocumentRestoreResponse(DocumentEditResponse):
    changed: bool = Field(description="False if there was nothing to undo, redo or bring back")


class PhotoTextStatusResponse(BaseModel):
    available: bool


class PhotoTextLine(BaseModel):
    text: str
    score: float = Field(description="Confidence from 0 to 1")
    box: list[float] = Field(description="x0, y0, x1, y1 as fractions of the upright photo")


class PhotoTextResponse(BaseModel):
    text: str = Field(description="The lines joined into paragraphs, which blank lines separate")
    lines: list[PhotoTextLine]
    sideways: bool = Field(description="The photo probably has to be turned by 90 degrees")


class ApplyImageStyleResponse(DocumentEditResponse):
    updated_count: int
    image_render_mode: Literal["inherit"] | ImageRenderMode


class DocumentAssetResponse(BaseModel):
    doc_id: str
    asset_name: str
    url: str
    width_mm: float
    height_mm: float


class ImportPreviewPage(BaseModel):
    page_index: int
    width_mm: float
    height_mm: float
    heading: str
    snippet: str
    thumb_url: str
    block_start: int | None = None
    block_end: int | None = None


class ImportDetectedSection(BaseModel):
    id: str
    title: str
    start_page: int
    end_page: int
    level: int
    confidence: float


class ImportPreviewManifest(BaseModel):
    preview_id: str
    filename: str
    file_type: Literal["pdf", "docx", "text"]
    page_count: int
    pages: list[ImportPreviewPage]
    detected_sections: list[ImportDetectedSection]


class DeletedPreviewResponse(DeletedResponse):
    preview_id: str


class CommittedDocument(BaseModel):
    doc_id: str
    title: str
    page_count: int


class CommitImportResponse(BaseModel):
    task_id: str
    documents: list[CommittedDocument]


# ---------------------------------------------------------------------------
# Layouts
# ---------------------------------------------------------------------------

class LayoutPresetsResponse(BaseModel):
    presets: list[LayoutPreset]


class LayoutPresetResponse(BaseModel):
    preset: LayoutPreset


class LayoutDefaultsResponse(BaseModel):
    config: LayoutConfig


class LayoutTaskResponse(BaseModel):
    layout_id: str
    task_id: str


class LayoutDetail(BaseModel):
    layout_id: str
    writer_id: str
    doc_id: str
    page_count: int
    config: LayoutConfig
    pages: list[LayoutPageSummary]
    # Set when the pages fill in the rows of a name list
    batch: BatchInfo | None


class RosterRow(BaseModel):
    # Row number in the spreadsheet
    row: int
    cells: list[str]


class RosterResponse(BaseModel):
    """A name list as text, with the header row taken out."""

    filename: str
    sheet: str | None
    sheets: list[str]
    columns: list[str]
    rows: list[RosterRow]
    # Things to check, such as repeated column names or digits lost by Excel
    notices: list[str]


class PagePathsJson(BaseModel):
    layout_id: str
    page_index: int
    width_mm: float
    height_mm: float
    bbox: BoxMM
    strokes: list[StrokeItem]
    stats: PageStats


class MathPreviewResponse(BaseModel):
    ok: bool
    latex: str
    width_mm: float
    height_mm: float
    strokes: list[list[float]]
    error: str | None


# ---------------------------------------------------------------------------
# Machine
# ---------------------------------------------------------------------------

class SerialPortInfo(BaseModel):
    device: str
    description: str
    hwid: str
    vid: int | None
    pid: int | None
    adapter: str
    recommended: bool


class SerialPortsResponse(BaseModel):
    ports: list[SerialPortInfo]


class MachineProfilesResponse(BaseModel):
    active_profile_id: str
    profiles: list[MachineProfile]


class MachineProfileResponse(BaseModel):
    profile: MachineProfile


class MachineConnectResponse(BaseModel):
    machine_state: MachineState
    profile_id: str
    mock: bool
    port: str
    grbl_settings: dict[str, float]


class MachineStateResponse(BaseModel):
    machine_state: MachineState


class PlannerBuffers(BaseModel):
    planner: int
    rx: int


class MachineAttention(BaseModel):
    """What the operator is needed for. ``id`` is unique per occurrence, so clients can remind once."""

    id: str
    kind: Literal["paper", "flip", "pen", "done", "fault"]
    message: str
    age_s: float


class MachineStatusResponse(MachineStateResponse):
    job_state: JobState | None
    grbl_state: str
    mpos: Vec3
    wpos: Vec3
    feed: float
    pen: Literal["up", "down"]
    buf: PlannerBuffers
    alarm_code: int | None
    mock: bool
    port: str
    page_pos: Vec2
    report_inches: bool
    grbl_version: str
    attention: MachineAttention | None
    # "stale": the steps changed, so the pen has to be zeroed again before writing
    work_zero: Literal["unknown", "set", "stale"]
    # Pages are placed by two marks instead of the profile's offset and rotation
    aligned: bool
    # How many marks of a new alignment have been recorded (0-2)
    alignment_marks: int
    # What a FRAMING machine is doing
    framing_kind: Literal["frame", "size_lines", "pen_trial", "nib_offsets", "brush_trial"] | None


class JogResponse(BaseModel):
    accepted: bool
    legacy: bool = False


class ZeroResponse(BaseModel):
    wpos: Vec3


class PenResponse(BaseModel):
    pen: Literal["up", "down"]


class MoveToResponse(BaseModel):
    wpos: Vec3
    target: Vec2


class MoveToStartResponse(MoveToResponse):
    source: Literal["resume_breakpoint", "page_first_stroke"]
    stroke_index: int


class HomeResponse(BaseModel):
    machine_state: MachineState
    wpos: Vec3
    mpos: Vec3


class RawCommandResponse(BaseModel):
    command: str
    ok: bool
    responses: list[str]
    wpos: Vec3


class FrameCheckResponse(BaseModel):
    machine_state: MachineState
    bbox: BoxMM


class GrblSettingInfo(BaseModel):
    key: str
    value: float
    name: str


class GrblSettingWarning(BaseModel):
    code: str
    message: str
    severity: Literal["info", "warn"]


class GrblSettingsResponse(BaseModel):
    settings: list[GrblSettingInfo]
    report_inches: bool
    grbl_version: str
    warnings: list[GrblSettingWarning]


class GrblSettingsWriteResponse(BaseModel):
    written: list[str]
    settings: dict[str, float]


class AlignmentMarkResponse(BaseModel):
    index: int
    page: Vec2
    machine: Vec2


class AlignmentResult(BaseModel):
    page_mm: Vec2
    offset_mm: Vec2
    rotation_deg: float
    # Rotation compared with the profile's own
    turned_deg: float
    page_distance_mm: float
    measured_distance_mm: float
    # How far each mark is missed
    residual_mm: float
    needs_size_calibration: bool


class AlignmentResponse(BaseModel):
    """``result`` or ``error`` is set once both marks are recorded; ``active`` is what is in force."""

    marks: list[AlignmentMarkResponse]
    page_mm: Vec2 | None
    result: AlignmentResult | None
    error: str | None
    active: AlignmentResult | None


class CalibrationAxis(BaseModel):
    """One size line: which firmware setting scales it and how long it may be."""

    key: Literal["$100", "$101"]
    steps: float | None
    default_mm: float
    max_mm: float


class SizeLines(BaseModel):
    horizontal_mm: float
    vertical_mm: float


class PenTrialGrid(BaseModel):
    """Rows are ``levels`` (lightest first), columns are ``feeds`` (slowest first)."""

    setting: Literal["z_down_mm", "servo_down", "laser_power"]
    levels: list[float]
    feeds: list[float]
    current_level: int
    current_feed: int
    level_step: float
    level_step_max: float
    note: str | None


class NibScales(BaseModel):
    """Scales that are on the paper, and which pens have drawn on them."""

    pen_ids: list[str]
    crossed: list[str]
    checked: list[str]


class BrushRange(BaseModel):
    """Deepest changes the travel of this pen allows."""

    lift_max_mm: float
    press_max_mm: float


class CalibrationResponse(BaseModel):
    horizontal: CalibrationAxis
    vertical: CalibrationAxis
    # Lines that are on the paper and not measured yet
    drawn_lines: SizeLines | None
    previous_steps: dict[str, float]
    pen_plan: PenTrialGrid | None
    pen_plan_error: str | None
    # Grid that is on the paper
    drawn_pen_trial: PenTrialGrid | None
    drawn_nib_scales: NibScales | None
    # None: this pen cannot change its height while writing
    brush_range: BrushRange | None
    # Rows that are on the paper, weakest first
    drawn_brush_trial: list[BrushConfig] | None


class StepCorrection(BaseModel):
    direction: Literal["horizontal", "vertical"]
    key: Literal["$100", "$101"]
    commanded_mm: float
    measured_mm: float
    error_mm: float
    error_pct: float
    old_steps: float
    new_steps: float
    # False: within what a ruler can tell, so the steps stay
    needed: bool


class StepCorrectionResponse(BaseModel):
    corrections: list[StepCorrection]


class StepsWrittenResponse(BaseModel):
    steps: dict[str, float]
    profile: MachineProfile


class MacroRunResponse(BaseModel):
    macro: str
    lines: list[str]
    responses: list[str]


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------

class SheetChange(BaseModel):
    """How to load the next sheet of a duplex job. Also in the ``paper_change_required`` event."""

    side: Literal["front", "back"]
    # The fronts are done: turn the whole stack over.
    flip: bool
    # For a back: the page already written on the front of the sheet to load.
    sheet_page_index: int | None
    # Whether that sheet lies on top of the turned stack.
    on_top: bool
    # When turning over: written fronts whose back stays empty.
    blank_backs: list[int]


class JobProgressData(BaseModel):
    """Also the payload of the WebSocket ``job.progress`` message."""

    job_id: str
    job_state: JobState
    page_index: int
    page_count: int
    duplex: bool = False  # Absent from progress stored by older versions.
    stroke_index: int
    stroke_total: int
    seg_index: int
    seg_total: int
    line_acked: int
    line_total: int
    pct: float
    pen_xy: Vec2
    elapsed_s: float
    eta_s: float
    draw_mm: float
    travel_mm: float


class JobPen(BaseModel):
    """A pen of a multi-colour layout; ``index`` is its place in ``LayoutConfig.ink.pens``."""

    index: int
    pen_id: str
    name: str
    color: str


class JobPenRun(BaseModel):
    """``pen`` draws the strokes from ``first_stroke`` up to the next run."""

    first_stroke: int
    pen: JobPen


class JobDetail(BaseModel):
    job_id: str
    layout_id: str
    job_state: JobState
    page_indices: list[int]
    duplex: bool
    # Strokes of the only page that are written; null for whole pages.
    selection: list[int] | None = None
    current_page_index: int
    # The sheet to load next, while the job waits for paper.
    next_page_index: int | None = None
    # How to load it; only for duplex jobs.
    next_sheet: SheetChange | None = None
    progress: JobProgressData | None
    # Multi-colour jobs: the pen in use or, while halted, the one needed to go on.
    pen: JobPen | None = None
    # Whether that is a different pen from the one in the holder.
    pen_change: bool = False


class RecoverableJob(BaseModel):
    """An interrupted job that can be continued from its breakpoint. Indices are 0-based."""

    job_id: str
    layout_id: str
    job_state: JobState
    document_name: str | None
    page_index: int
    stroke_index: int
    stroke_total: int
    remaining_pages: list[int]
    duplex: bool
    # Strokes of the page that were to be written, null for all; `stroke_index` counts within them.
    selection: list[int] | None
    # Set when a duplex job continues on a sheet that is not loaded yet.
    next_sheet: SheetChange | None
    interrupted_at: str
    # Which sheet of a name list `page_index` belongs to
    record_title: str | None
    # Written with an alignment, which has to be measured again before going on
    aligned: bool
    # Multi-colour jobs: the pen the breakpoint needs, and those of the whole page.
    pen: JobPen | None = None
    pen_runs: list[JobPenRun] = Field(default_factory=list)


class CurrentJobResponse(BaseModel):
    active: JobDetail | None
    recoverable: RecoverableJob | None


class JobStopPoint(BaseModel):
    """Where the pen stopped, 0-based."""

    page_index: int
    stroke_index: int
    # Unknown when the job ended before its first progress report.
    stroke_total: int | None


class JobBatchProgress(BaseModel):
    source_name: str
    # Records this job was to write, and those written completely
    record_count: int
    records_done: int
    # The record to go on with, when the job is unfinished
    next_record: str | None


class JobHistoryItem(BaseModel):
    """One past or running job. Fields that older versions did not record are null."""

    job_id: str
    # "interrupted": the program or the computer went down while writing
    status: Literal["active", "completed", "aborted", "failed", "interrupted"]
    end_reason: str | None
    document_name: str | None
    writer_name: str | None
    # In writing order: a duplex job has all fronts first
    page_indices: list[int]
    duplex: bool
    # Only some strokes of the page were to be written
    partial: bool
    # Pages of the whole layout, of which `page_indices` were to be written
    layout_page_count: int | None
    pages_done: int
    batch: JobBatchProgress | None
    stopped_at: JobStopPoint | None
    started_at: str
    ended_at: str | None
    # From start to end, pauses and paper changes included
    duration_s: int | None
    # The interrupted job this one continued, and the job that continued this one
    recovered_from: str | None
    continued_by: str | None
    # Why it cannot be written again; null when it can
    rewrite_blocker: str | None


class JobHistoryResponse(BaseModel):
    jobs: list[JobHistoryItem]
    total: int


class JobRewriteResponse(BaseModel):
    job_id: str
    layout_id: str
    # Null when only writing regions were written, without a document
    doc_id: str | None
    document_name: str | None
    # In writing order: a duplex job has all fronts first
    page_indices: list[int]
    duplex: bool
    # Strokes of the only page that were written; null for whole pages
    selection: list[int] | None
    # The document, writer, or program changed since: composing again would give another result
    source_changed: bool


class JobStartedResponse(BaseModel):
    job_id: str
    job_state: JobState


class JobStateResponse(BaseModel):
    job_state: JobState


class JobControlResponse(JobStateResponse):
    machine_state: MachineState


class PaperReadyResponse(JobStateResponse):
    page_index: int


# ---------------------------------------------------------------------------
# Writing queue
# ---------------------------------------------------------------------------

class QueueItem(BaseModel):
    item_id: str
    layout_id: str
    # Null for writing regions without a document from older versions
    document_name: str | None
    page_indices: list[int]
    duplex: bool
    # "stopped": writing began but did not get to the end
    status: QueueStatus
    # Places left blank because the writer lacks the character
    missing_count: int
    # The pen to put in first, for multi-colour layouts
    first_pen: JobPen | None
    # Why it cannot be written any more; null when it can
    blocker: str | None


class QueueResponse(BaseModel):
    items: list[QueueItem]
    # The item to write next; null when none is waiting
    next_item_id: str | None
    # Whether that one goes on with the zero point of the one before, even with auto-zero on
    keeps_zero: bool


class QueueJobStartedResponse(JobStartedResponse):
    page_index: int


# ---------------------------------------------------------------------------
# Handoff from an AI assistant
# ---------------------------------------------------------------------------

class LayoutHandoff(BaseModel):
    handoff_id: str
    layout_id: str
    doc_id: str
    document_name: str
    page_count: int
    note: str
    created_at: str


class HandoffResponse(BaseModel):
    handoff: LayoutHandoff | None


# ---------------------------------------------------------------------------
# Phones
# ---------------------------------------------------------------------------

class PairedPhone(BaseModel):
    device_id: str
    name: str
    paired_at: str
    # Seconds since it last asked for the progress
    idle_s: float


class PhoneStatusResponse(BaseModel):
    open: bool
    port: int | None
    # The program runs under WSL, where phones usually cannot reach it
    wsl: bool
    devices: list[PairedPhone]


class PhoneLink(BaseModel):
    address: str
    url: str


class PhonePairingResponse(BaseModel):
    # One for each local network this computer is in, the most likely one first
    links: list[PhoneLink]
    expires_in_s: float


# ---------------------------------------------------------------------------
# Updates
# ---------------------------------------------------------------------------

class ReleaseNotes(BaseModel):
    version: str
    published_at: str | None
    prerelease: bool
    # Markdown, as written by the author of the release
    notes: str


class ChangelogResponse(BaseModel):
    current_version: str
    # Newest first
    releases: list[ReleaseNotes]


class UpdateRelease(ReleaseNotes):
    title: str
    url: str


class UpdateResult(BaseModel):
    """How the last installation ended."""

    version: str
    ok: bool
    message: str
    finished_at: str


class UpdateMirror(BaseModel):
    # Value of the setting download_mirror
    id: str
    name: str


class UpdateStatusResponse(BaseModel):
    """Also the payload of the WebSocket ``update.status`` message."""

    current_version: str
    settings: UpdateSettings
    # GitHub mirrors to choose from
    mirrors: list[UpdateMirror]
    phase: Literal["idle", "checking", "downloading"]
    progress: float
    error: str | None
    checked_at: str | None
    latest_version: str | None
    # Every newer version, newest first
    releases: list[UpdateRelease]
    # False while the newest release has no package that can be verified
    has_package: bool
    package_size: int | None
    # Downloaded and verified; installed on the next start
    ready_version: str | None
    # A job stopped partway, so the update is not installed automatically
    waits_for_job: bool
    # source: not a release bundle; launcher: not started by the launcher script
    install_blocked: Literal["source", "launcher"] | None
    last_result: UpdateResult | None


class UpdateRestartResponse(BaseModel):
    restarting: bool


# ---------------------------------------------------------------------------
# Settings backup
# ---------------------------------------------------------------------------

class SettingsBackupResponse(BaseModel):
    backup: SettingsBackup


class BackupChange(BaseModel):
    field: str
    before: Any
    after: Any


class BackupItem(BaseModel):
    # Names the item in the choices of the import request
    key: str
    # template: saved with 「保存当前」, kept by the browser
    kind: Literal["profile", "preset", "template"]
    name: str
    status: Literal["new", "same", "conflict"]
    existing_name: str | None
    changes: list[BackupChange]
    notes: list[str]


class BackupActiveProfile(BaseModel):
    key: str
    name: str


class BackupPreviewResponse(BaseModel):
    app_version: str
    created_at: str
    items: list[BackupItem]
    preferences: dict[str, Any]
    # Settings in the file that this version does not know
    ignored: list[str]
    # Profile in use when the backup was made; null while a machine is connected
    active_profile: BackupActiveProfile | None
    # Switch for cleaning up old layouts; null when the file has none or it is the same here
    auto_clean_layouts: bool | None
    # Why the import would be refused right now
    blocked: str | None


class BackupImportResponse(BaseModel):
    created: int
    overwritten: int
    skipped: int
    # The whole new list, for the browser to store
    custom_presets: list[dict[str, Any]]


# ---------------------------------------------------------------------------
# Writing with a language model
# ---------------------------------------------------------------------------

class AiPreset(BaseModel):
    id: str
    label: str
    protocol: Literal["openai", "anthropic"]
    base_url: str


class AiSettingsResponse(BaseModel):
    """The key itself, or a part of it, is never returned."""

    # None until a provider was chosen
    protocol: Literal["openai", "anthropic"] | None
    base_url: str
    model: str
    max_output_tokens: int
    # The exact address that text is sent to
    request_url: str | None
    is_local: bool
    has_key: bool
    key_required: bool
    # Whether the file mode keeps other accounts of this computer out; false on Windows, None without a key
    key_is_private: bool | None
    # The user agreed to sending text to this address
    confirmed: bool
    ready: bool
    presets: list[AiPreset]


class AiStreamEvent(BaseModel):
    """One line of the answer of ``/ai/generate``. ``done`` or ``error`` is always the last one."""

    type: Literal["thinking", "delta", "done", "error"]
    # delta
    text: str | None = None
    # done; truncated: a length limit was reached; filtered: the provider broke off
    reason: Literal["complete", "truncated", "filtered"] | None = None
    # error
    code: str | None = None
    message: str | None = None
    # The provider's own words, without anything that looks like a key
    detail: str | None = None
