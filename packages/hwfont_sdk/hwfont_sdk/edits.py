"""Adjusting single variants by hand, with a way back to how they were.

The first edit of a variant stores its original row in the font itself (`variant_originals`), so the
way back survives restarts, export and import, and a restored variant is the same row as before.
Readers that do not know the table ignore it.
"""

from __future__ import annotations

from collections.abc import Sequence
import hashlib
from pathlib import Path
import shutil
import sqlite3

import numpy as np

from hwfont_sdk.codec import MAX_STROKES, encode_strokes
from hwfont_sdk.reader import HwFontReader
from hwfont_sdk.schema import HwFontMeta, classify_char
from hwfont_sdk.verify import hash_glyph_rows
from hwfont_sdk.writer import HwFontWriter

MAX_POINTS_PER_STROKE = 120
MAX_TOTAL_POINTS = 450

# Everything about a variant except which one it is
_COLUMNS = (
    "source, quality, weight, stroke_count, point_count, "
    "bbox_x0, bbox_y0, bbox_x1, bbox_y1, advance, strokes, created_at"
)
_DDL = f"""
CREATE TABLE IF NOT EXISTS variant_originals (
    variant_id INTEGER PRIMARY KEY REFERENCES variants(variant_id) ON DELETE CASCADE,
    {_COLUMNS}
)
"""


def _open(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)


def _has_edits(conn: sqlite3.Connection, schema: str = "main") -> bool:
    row = conn.execute(f"SELECT 1 FROM {schema}.sqlite_master WHERE name = 'variant_originals'")  # noqa: S608
    return row.fetchone() is not None


def revision(source: str, strokes: Sequence[np.ndarray]) -> str:
    """Changes whenever the variant does; tells an editor that somebody else saved in between."""
    return hashlib.sha256(source.encode() + b"\0" + encode_strokes(strokes)).hexdigest()[:16]


def edited_variants(font: str | Path) -> dict[int, str]:
    """Variants that differ from how they came into the font: `{variant_id: char}`."""
    conn = _open(Path(font).resolve())
    try:
        if not _has_edits(conn):
            return {}
        return dict(
            conn.execute(
                "SELECT variant_id, char FROM variant_originals JOIN variants USING (variant_id) "
                "JOIN glyphs USING (glyph_id)"
            )
        )
    finally:
        conn.close()


def unedited_sha256(font: str | Path) -> str:
    """`content_sha256` the font would have if every edit were undone."""
    conn = _open(Path(font).resolve())
    try:
        if not _has_edits(conn):
            joined, source, advance, strokes = "", "v.source", "v.advance", "v.strokes"
        else:
            joined = "LEFT JOIN variant_originals o ON o.variant_id = v.variant_id"
            source, advance, strokes = (
                f"CASE WHEN o.variant_id IS NULL THEN v.{c} ELSE o.{c} END" for c in ("source", "advance", "strokes")
            )
        return hash_glyph_rows(
            conn.execute(
                f"SELECT g.codepoint, g.char, g.advance, v.variant_no, {source}, {advance}, {strokes} "  # noqa: S608
                f"FROM glyphs g JOIN variants v ON v.glyph_id = g.glyph_id {joined} "
                "ORDER BY g.codepoint, v.variant_no"
            )
        )
    finally:
        conn.close()


def check_strokes(strokes: Sequence[np.ndarray], allow: Sequence[np.ndarray] = ()) -> None:
    """Raise ValueError unless `strokes` can be stored; a glyph already beyond a limit may stay there."""
    if not strokes:
        raise ValueError("字形不能为空，至少要有一笔")
    if len(strokes) > max(MAX_STROKES, len(allow)):
        raise ValueError(f"最多 {MAX_STROKES} 笔，现在有 {len(strokes)} 笔")
    longest = max([MAX_POINTS_PER_STROKE, *(len(s) for s in allow)])
    for i, s in enumerate(strokes):
        if s.ndim != 2 or s.shape[1] != 2 or len(s) < 2:
            raise ValueError(f"第 {i + 1} 笔至少要有 2 个点")
        if len(s) > longest:
            raise ValueError(f"第 {i + 1} 笔有 {len(s)} 个点，最多 {longest} 个")
        if s.min() < 0 or s.max() > 1000:
            raise ValueError(f"第 {i + 1} 笔有点超出字框（坐标应在 0 到 1000 之间）")
    total, limit = sum(map(len, strokes)), max(MAX_TOTAL_POINTS, sum(map(len, allow)))
    if total > limit:
        raise ValueError(f"共 {total} 个点，最多 {limit} 个")
    if not np.ptp(np.vstack(strokes), axis=0).any():
        raise ValueError("所有点都在同一处，写不出字")


def _begin(font: str | Path, out: str | Path) -> tuple[Path, Path, HwFontWriter]:
    base, dest = Path(font).resolve(), Path(out).resolve()
    with HwFontReader(base) as reader:
        meta = reader.meta
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(base, dest)
    return base, dest, HwFontWriter.append_to(dest, meta)


def _finish(base: Path, dest: Path, writer: HwFontWriter, touched: Sequence[int]) -> HwFontMeta:
    """Finalize, then prove that nothing but the variants in `touched` changed."""
    conn = writer._conn
    if _has_edits(conn) and not conn.execute("SELECT 1 FROM variant_originals LIMIT 1").fetchone():
        conn.execute("DROP TABLE variant_originals")
    writer.finalize()
    with HwFontReader(dest) as reader:
        report, meta = reader.verify(), reader.meta
    if not report.ok:
        raise RuntimeError(f"修改后的字库校验失败：{'; '.join(report.errors)}")
    conn = _open(dest)
    try:
        conn.execute("ATTACH DATABASE ? AS old", (f"{base.as_uri()}?mode=ro",))
        ids = ",".join(str(int(i)) for i in touched) or "NULL"
        for table in ("glyphs", "variants", "kerning", "variant_assets"):
            only = f"WHERE variant_id NOT IN ({ids})" if table == "variants" and touched else ""
            for a, b in (("old", "main"), ("main", "old")):
                query = f"SELECT * FROM {a}.{table} {only} EXCEPT SELECT * FROM {b}.{table}"  # noqa: S608
                if conn.execute(f"SELECT EXISTS ({query})").fetchone()[0]:  # noqa: S608
                    raise RuntimeError(f"其他字形发生变化，已放弃这次修改：{table}")
    finally:
        conn.close()
    return meta


def edit_variant(font: str | Path, out: str | Path, variant_id: int, strokes: Sequence[np.ndarray]) -> HwFontMeta:
    """Write `out`: a copy of `font` in which one variant has new strokes. `font` is only read."""
    base, dest, writer = _begin(font, out)
    try:
        conn = writer._conn
        conn.execute(_DDL)
        conn.execute(
            f"INSERT OR IGNORE INTO variant_originals (variant_id, {_COLUMNS}) "  # noqa: S608
            f"SELECT variant_id, {_COLUMNS} FROM variants WHERE variant_id = ?",
            (variant_id,),
        )
        row = conn.execute(
            "SELECT o.advance, o.bbox_x1, g.char FROM variant_originals o JOIN variants v USING (variant_id) "
            "JOIN glyphs g USING (glyph_id) WHERE variant_id = ?",
            (variant_id,),
        ).fetchone()
        if row is None:
            raise KeyError(variant_id)
        advance, right, char = row
        pts = np.vstack(strokes)
        (x0, y0), (x1, y1) = pts.min(axis=0).tolist(), pts.max(axis=0).tolist()
        if advance is not None and classify_char(char) != "cjk":
            # Letters and punctuation are spaced by their ink, which may have become wider
            advance = int(np.clip(advance + x1 - right, 0, 2000))
        conn.execute(
            "UPDATE variants SET source = 'manual', stroke_count = ?, point_count = ?, bbox_x0 = ?, bbox_y0 = ?, "
            "bbox_x1 = ?, bbox_y1 = ?, advance = ?, strokes = ? WHERE variant_id = ?",
            (len(strokes), len(pts), x0, y0, x1, y1, advance, encode_strokes(strokes), variant_id),
        )
        return _finish(base, dest, writer, [variant_id])
    except BaseException:
        writer.close()
        dest.unlink(missing_ok=True)
        raise


def _put_back(conn: sqlite3.Connection, variant_id: int) -> None:
    conn.execute(
        f"UPDATE variants SET ({_COLUMNS}) = "  # noqa: S608
        f"(SELECT {_COLUMNS} FROM variant_originals WHERE variant_id = ?) WHERE variant_id = ?",
        (variant_id, variant_id),
    )
    conn.execute("DELETE FROM variant_originals WHERE variant_id = ?", (variant_id,))


def restore_variant(font: str | Path, out: str | Path, variant_id: int) -> HwFontMeta:
    """Write `out`: a copy of `font` in which one variant is as it was before its first edit."""
    if variant_id not in edited_variants(font):
        raise KeyError(variant_id)
    base, dest, writer = _begin(font, out)
    try:
        _put_back(writer._conn, variant_id)
        return _finish(base, dest, writer, [variant_id])
    except BaseException:
        writer.close()
        dest.unlink(missing_ok=True)
        raise


def _plan(older: Path, current: Path) -> tuple[list[int], list[int], list[str]]:
    """Edits of `current` to copy into `older`, edits of `older` undone since, and characters that lose one."""
    kept, lost = [], []
    conn = _open(older)
    try:
        conn.execute("ATTACH DATABASE ? AS cur", (f"{current.as_uri()}?mode=ro",))
        in_older = {}
        if _has_edits(conn):
            in_older = dict(conn.execute("SELECT variant_id, strokes FROM main.variant_originals"))
        in_current = {}
        if _has_edits(conn, "cur"):
            in_current = {
                vid: (cp, ch, blob)
                for vid, cp, ch, blob in conn.execute(
                    "SELECT o.variant_id, g.codepoint, g.char, o.strokes FROM cur.variant_originals o "
                    "JOIN cur.variants v USING (variant_id) JOIN cur.glyphs g USING (glyph_id)"
                )
            }
        for vid, (cp, ch, blob) in in_current.items():
            row = conn.execute(
                "SELECT g.codepoint, v.strokes FROM main.variants v JOIN main.glyphs g USING (glyph_id) "
                "WHERE variant_id = ?",
                (vid,),
            ).fetchone()
            # A deleted variant's number can be given to another one, hence the look at the strokes
            same = row is not None and row[0] == cp and in_older.get(vid, row[1]) == blob
            if same:
                kept.append(vid)
            else:
                lost.append(ch)
        return kept, [vid for vid in in_older if vid not in in_current], sorted(set(lost))
    finally:
        conn.close()


def lost_edits(older: str | Path, current: str | Path) -> list[str]:
    """Characters whose edits cannot be carried over when `current` is replaced by `older`."""
    return _plan(Path(older).resolve(), Path(current).resolve())[2]


def carry_edits(older: str | Path, current: str | Path, out: str | Path) -> HwFontMeta:
    """Write `out`: `older`, with the variants both fonts have edited exactly as they are in `current`."""
    source = Path(current).resolve()
    kept, undone, _ = _plan(Path(older).resolve(), source)
    base, dest, writer = _begin(older, out)
    try:
        conn = writer._conn
        for vid in undone:
            _put_back(conn, vid)
        if kept:
            conn.execute(_DDL)
            conn.commit()  # ATTACH is not allowed inside a transaction
            conn.execute("ATTACH DATABASE ? AS cur", (str(source),))
            for vid in kept:
                conn.execute(
                    f"INSERT OR REPLACE INTO main.variant_originals (variant_id, {_COLUMNS}) "  # noqa: S608
                    f"SELECT variant_id, {_COLUMNS} FROM cur.variant_originals WHERE variant_id = ?",
                    (vid,),
                )
                conn.execute(
                    f"UPDATE main.variants SET ({_COLUMNS}) = "  # noqa: S608
                    f"(SELECT {_COLUMNS} FROM cur.variants WHERE variant_id = ?) WHERE variant_id = ?",
                    (vid, vid),
                )
            conn.commit()
            conn.execute("DETACH DATABASE cur")
        return _finish(base, dest, writer, [*kept, *undone])
    except BaseException:
        writer.close()
        dest.unlink(missing_ok=True)
        raise
