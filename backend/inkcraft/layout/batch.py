"""Fill the writing regions of one template with each row of a name list."""

from __future__ import annotations

from collections import Counter

from hwfont_sdk.reader import HwFontReader
from inkcraft.api.schemas import (
    BatchInfo,
    BatchIssue,
    BatchRecord,
    BatchRecordInput,
    ComposedPage,
    LayoutConfig,
)
from inkcraft.docparse.docir import DocIR
from inkcraft.layout.compose.regions import RegionFit
from inkcraft.layout.compose.rules import ComposeProgressCB, DrawingResolver, WriterResolver
from inkcraft.layout.composer import compose_document

MAX_PAGES = 1000
# Automatic shrinking below this share of the chosen size is worth a look before writing.
_SHRUNK_BELOW = 0.7


def record_config(config: LayoutConfig, record: BatchRecordInput, number: int) -> LayoutConfig:
    """The template's settings with this record's text; the same text looks different on each sheet."""
    regions = [
        region.model_copy(update={"text": record.texts[region.region_id]})
        if region.region_id in record.texts
        else region
        for region in config.regions
    ]
    perturb = config.perturb.model_copy(update={"seed": (config.perturb.seed + number) % 2**32})
    return config.model_copy(update={"regions": regions, "perturb": perturb})


def compose_batch(
    doc: DocIR,
    reader: HwFontReader | None,
    config: LayoutConfig,
    source_name: str,
    columns: dict[str, str],
    records: list[BatchRecordInput],
    progress_cb: ComposeProgressCB | None = None,
    writer_resolver: WriterResolver | None = None,
    drawing_resolver: DrawingResolver | None = None,
) -> tuple[list[ComposedPage], BatchInfo]:
    """Compose every record on pages of its own, numbered through; blank pages are left out."""
    pages: list[ComposedPage] = []
    template_pages: list[int] = []
    out: list[BatchRecord] = []
    for number, record in enumerate(records):
        if progress_cb is not None:
            progress_cb("compose", number / len(records), f"正在排版第 {number + 1} / {len(records)} 份")
        fits: list[RegionFit] = []
        composed = compose_document(
            doc,
            reader,
            record_config(config, record, number),
            writer_resolver=writer_resolver,
            fits_out=fits,
            drawing_resolver=drawing_resolver,
        )
        issues = _issues(record, columns, composed, fits)
        written = [page for page in composed if page.strokes]
        first_page = len(pages) if written else None
        for page in written:
            template_pages.append(page.page_index)
            pages.append(_renumbered(page, len(pages)))
        if len(pages) > MAX_PAGES:
            raise ValueError(f"名单排出的页数超过 {MAX_PAGES} 页，请把名单分成几份")
        out.append(
            BatchRecord(
                **record.model_dump(), first_page=first_page, page_count=len(written), issues=issues
            )
        )
    if not pages:
        raise ValueError("名单中没有可写的内容，请检查列与书写区域的对应关系")
    return pages, BatchInfo(
        source_name=source_name, columns=columns, records=out, template_pages=template_pages
    )


def _renumbered(page: ComposedPage, page_index: int) -> ComposedPage:
    missing = [
        box.model_copy(update={"page_index": page_index, "id": f"p{page_index}:{box.id}"})
        for box in page.missing_glyphs
    ]
    return page.model_copy(update={"page_index": page_index, "missing_glyphs": missing})


def _issues(
    record: BatchRecordInput, columns: dict[str, str], pages: list[ComposedPage], fits: list[RegionFit]
) -> list[BatchIssue]:
    missing: dict[str, Counter[str]] = {}
    for page in pages:
        for box in page.missing_glyphs:
            missing.setdefault(box.block_id or "", Counter())[box.char] += 1

    issues: list[BatchIssue] = []
    for region_id, column in columns.items():
        def add(kind: str, message: str, region_id: str = region_id, column: str = column) -> None:
            issues.append(BatchIssue(region_id=region_id, column=column, kind=kind, message=message))  # type: ignore[arg-type]

        if not record.texts.get(region_id, "").strip():
            add("empty", "单元格是空的，这里不写")
            continue
        chars = missing.get(f"region:{region_id}")
        if chars:
            add("missing_glyph", f"字库缺字：{'、'.join(chars)}")
        region_fits = [fit for fit in fits if fit.region_id == region_id]
        if any(fit.overflow for fit in region_fits):
            add("overflow", "文字超出书写区域")
        elif any(fit.font_mm < fit.wanted_font_mm * _SHRUNK_BELOW for fit in region_fits):
            smallest = min(fit.font_mm for fit in region_fits)
            add("shrunk", f"文字较长，字号自动缩小到 {smallest:.1f} mm")
    return issues


def record_number_at(batch: BatchInfo, page_index: int) -> int | None:
    """Position in the list of the record written on ``page_index``."""
    for number, record in enumerate(batch.records):
        if record.first_page is not None and 0 <= page_index - record.first_page < record.page_count:
            return number
    return None


def record_title(batch: BatchInfo, page_index: int) -> str | None:
    number = record_number_at(batch, page_index)
    if number is None:
        return None
    record = batch.records[number]
    return f"第 {number + 1} / {len(batch.records)} 份「{record.label}」（名单第 {record.row} 行）"


def two_sided_sheets_match(batch: BatchInfo, page_indices: list[int]) -> bool:
    """Whether writing pages 1 and 2, 3 and 4 … on one sheet keeps to the sheets of the template.

    Records of one page, or with a blank page left out, would put two people on the same sheet.
    """
    template = batch.template_pages
    for page in page_indices:
        if template[page] % 2 != page % 2:
            return False
        if page % 2 == 1 and (
            template[page - 1] != template[page] - 1
            or record_number_at(batch, page - 1) != record_number_at(batch, page)
        ):
            return False
    return True
