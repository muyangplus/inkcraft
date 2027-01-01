"""SQLite persistence layer (WAL mode) for documents, layouts, jobs, checkpoints, profiles, and tasks."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import threading
from typing import Any

from inkcraft.api.schemas import MachineProfile


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS machine_profiles (
    profile_id  TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    is_active   INTEGER NOT NULL DEFAULT 0,
    config_json TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
    doc_id      TEXT PRIMARY KEY,
    filename    TEXT NOT NULL,
    file_type   TEXT NOT NULL,
    sha256      TEXT NOT NULL,
    page_count  INTEGER NOT NULL DEFAULT 0,
    status      TEXT NOT NULL,
    meta_json   TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS layouts (
    layout_id    TEXT PRIMARY KEY,
    doc_id       TEXT NOT NULL,
    writer_id    TEXT NOT NULL,
    cache_key    TEXT NOT NULL,
    config_json  TEXT NOT NULL,
    page_count   INTEGER NOT NULL,
    summary_json TEXT NOT NULL,
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_layouts_cache ON layouts(cache_key);
CREATE INDEX IF NOT EXISTS idx_layouts_doc ON layouts(doc_id);

CREATE TABLE IF NOT EXISTS jobs (
    job_id             TEXT PRIMARY KEY,
    layout_id          TEXT NOT NULL,
    profile_id         TEXT NOT NULL,
    state              TEXT NOT NULL,
    page_indices_json  TEXT NOT NULL,
    duplex             INTEGER NOT NULL DEFAULT 0,
    current_page_index INTEGER NOT NULL DEFAULT 0,
    last_stroke_index  INTEGER NOT NULL DEFAULT 0,
    last_line_acked    INTEGER NOT NULL DEFAULT 0,
    saved_wpos_json    TEXT,
    progress_json      TEXT,
    error_message      TEXT,
    created_at         TEXT NOT NULL,
    updated_at         TEXT NOT NULL,
    aligned            INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS job_checkpoints (
    checkpoint_id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id        TEXT NOT NULL,
    page_index    INTEGER NOT NULL,
    stroke_index  INTEGER NOT NULL,
    line_acked    INTEGER NOT NULL,
    wpos_json     TEXT,
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_job_checkpoints_job ON job_checkpoints(job_id);

-- Layouts to write one after another. `job_id` is set once writing began; how far it got is in `jobs`.
CREATE TABLE IF NOT EXISTS write_queue (
    item_id           TEXT PRIMARY KEY,
    position          INTEGER NOT NULL,
    layout_id         TEXT NOT NULL,
    page_indices_json TEXT NOT NULL,
    duplex            INTEGER NOT NULL DEFAULT 0,
    document_name     TEXT,
    job_id            TEXT,
    added_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    task_id     TEXT PRIMARY KEY,
    kind        TEXT NOT NULL,
    state       TEXT NOT NULL,
    stage       TEXT NOT NULL,
    pct         REAL NOT NULL DEFAULT 0.0,
    page        INTEGER,
    page_count  INTEGER,
    message     TEXT NOT NULL DEFAULT '',
    result_json TEXT,
    error_text  TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
"""

# Columns added after a table was first released. `CREATE TABLE IF NOT EXISTS` leaves existing
# databases without them; rows from before keep the default; NULL means "not recorded".
_ADDED_COLUMNS: dict[str, dict[str, str]] = {
    "layouts": {
        "batch_json": "TEXT",  # BatchInfo of layouts made from a name list
        "last_used_at": "TEXT",  # NULL: not since created_at
        "files_state": "TEXT",  # NULL: complete; "removing" or "removed" by the cleanup of old layouts
    },
    "jobs": {
        "document_name": "TEXT",
        "writer_name": "TEXT",
        "recovered_from": "TEXT",
        "duplex": "INTEGER NOT NULL DEFAULT 0",  # Older jobs were all written in page order.
        "aligned": "INTEGER NOT NULL DEFAULT 0",
        "selection_json": "TEXT",  # NULL: the whole pages, not only some strokes of one
    },
}

# Layouts are kept if a newer version stored something in a column that is not listed here.
_LAYOUT_COLUMNS = frozenset(
    {
        "layout_id", "doc_id", "writer_id", "cache_key", "config_json", "page_count", "summary_json",
        "created_at", *_ADDED_COLUMNS["layouts"],
    }
)  # fmt: skip
_LAST_USED = "COALESCE(last_used_at, created_at)"
# Whether a layout is needed according to the database; parameters: unused_since, keep_recent.
_REMOVABLE_LAYOUT = f"""
    files_state IS NULL
    AND {_LAST_USED} < ?
    AND NOT EXISTS (SELECT 1 FROM jobs WHERE jobs.layout_id = layouts.layout_id)
    AND NOT EXISTS (SELECT 1 FROM write_queue WHERE write_queue.layout_id = layouts.layout_id)
    AND layout_id NOT IN (
        SELECT layout_id FROM layouts WHERE files_state IS NULL ORDER BY {_LAST_USED} DESC, rowid DESC LIMIT ?
    )
"""
_LAYOUT_USE_RESOLUTION = timedelta(minutes=10)
# On added columns, so these come after them. The first one answers _REMOVABLE_LAYOUT by itself:
# in the table those columns lie behind the page summaries, which can take a megabyte per row.
_INDEXES_SQL = """
CREATE INDEX IF NOT EXISTS idx_layouts_use ON layouts(files_state, last_used_at, created_at, layout_id);
CREATE INDEX IF NOT EXISTS idx_jobs_layout ON jobs(layout_id);
"""


class Database:
    """Thread-safe SQLite database wrapper for app.db."""

    def __init__(self, db_path: Path, default_profiles_path: Path | None = None) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode = WAL")
            self._conn.execute("PRAGMA synchronous = NORMAL")
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.executescript(SCHEMA_SQL)
            self._add_missing_columns()
            self._conn.executescript(_INDEXES_SQL)
            self._conn.commit()
        if default_profiles_path is not None:
            self.seed_profiles(default_profiles_path)

    def _add_missing_columns(self) -> None:
        for table, columns in _ADDED_COLUMNS.items():
            present = {row["name"] for row in self._conn.execute(f"PRAGMA table_info({table})")}
            for name, sql_type in columns.items():
                if name not in present:
                    self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {sql_type}")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ------------------------------------------------------------------
    # Machine Profiles
    # ------------------------------------------------------------------

    def seed_profiles(self, profiles_path: Path) -> None:
        """Insert shipped profiles that are missing (never overwrites user edits)."""
        with self._lock:
            count = self._conn.execute("SELECT COUNT(*) FROM machine_profiles").fetchone()[0]
            profiles: list[MachineProfile] = []
            if profiles_path.is_file():
                raw = json.loads(profiles_path.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    for item in raw:
                        profiles.append(MachineProfile(**item))
            if not profiles:
                profiles.append(MachineProfile())

            now = _utc_now()
            for idx, prof in enumerate(profiles):
                self._conn.execute(
                    """
                    INSERT OR IGNORE INTO machine_profiles
                        (profile_id, name, is_active, config_json, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        prof.profile_id,
                        prof.name,
                        1 if (idx == 0 and count == 0) else 0,
                        prof.model_dump_json(),
                        now,
                    ),
                )
            self._conn.commit()

    def list_profiles(self) -> tuple[str | None, list[MachineProfile]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT profile_id, is_active, config_json FROM machine_profiles ORDER BY rowid ASC"
            ).fetchall()
            active_id: str | None = None
            result: list[MachineProfile] = []
            for row in rows:
                prof = MachineProfile.model_validate_json(row["config_json"])
                result.append(prof)
                if row["is_active"]:
                    active_id = row["profile_id"]
            if active_id is None and result:
                active_id = result[0].profile_id
            return active_id, result

    def get_profile(self, profile_id: str) -> MachineProfile | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT config_json FROM machine_profiles WHERE profile_id = ?",
                (profile_id,),
            ).fetchone()
            if row is None:
                return None
            return MachineProfile.model_validate_json(row["config_json"])

    def upsert_profile(self, profile: MachineProfile, *, set_active: bool = False) -> MachineProfile:
        self.upsert_profiles([profile], active_profile_id=profile.profile_id if set_active else None)
        return profile

    def upsert_profiles(
        self, profiles: list[MachineProfile], *, active_profile_id: str | None = None
    ) -> None:
        """Store all profiles, or none of them if one fails."""
        with self._lock:
            try:
                for profile in profiles:
                    self._write_profile(profile)
                if active_profile_id is not None:
                    self._conn.execute(
                        "UPDATE machine_profiles SET is_active = (profile_id = ?)", (active_profile_id,)
                    )
                self._conn.commit()
            except BaseException:
                self._conn.rollback()
                raise

    def _write_profile(self, profile: MachineProfile) -> None:
        self._conn.execute(
            """
            INSERT INTO machine_profiles (profile_id, name, is_active, config_json, updated_at)
            VALUES (?, ?, 0, ?, ?)
            ON CONFLICT(profile_id) DO UPDATE SET
                name = excluded.name,
                config_json = excluded.config_json,
                updated_at = excluded.updated_at
            """,
            (profile.profile_id, profile.name, profile.model_dump_json(), _utc_now()),
        )

    def set_active_profile(self, profile_id: str) -> None:
        with self._lock:
            self._conn.execute("UPDATE machine_profiles SET is_active = 0")
            self._conn.execute(
                "UPDATE machine_profiles SET is_active = 1, updated_at = ? WHERE profile_id = ?",
                (_utc_now(), profile_id),
            )
            self._conn.commit()

    # ------------------------------------------------------------------
    # Documents
    # ------------------------------------------------------------------

    def upsert_document(
        self,
        *,
        doc_id: str,
        filename: str,
        file_type: str,
        sha256: str,
        page_count: int = 0,
        status: str = "parsing",
        meta: dict[str, Any] | None = None,
    ) -> None:
        now = _utc_now()
        meta_json = json.dumps(meta, ensure_ascii=False) if meta is not None else None
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO documents
                    (doc_id, filename, file_type, sha256, page_count, status, meta_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(doc_id) DO UPDATE SET
                    filename = excluded.filename,
                    file_type = excluded.file_type,
                    sha256 = excluded.sha256,
                    page_count = excluded.page_count,
                    status = excluded.status,
                    meta_json = COALESCE(excluded.meta_json, documents.meta_json),
                    updated_at = excluded.updated_at
                """,
                (doc_id, filename, file_type, sha256, page_count, status, meta_json, now, now),
            )
            self._conn.commit()

    def get_document(self, doc_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM documents WHERE doc_id = ?", (doc_id,)
            ).fetchone()
            if row is None:
                return None
            return self._row_to_doc(row)

    def list_documents(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM documents ORDER BY created_at DESC"
            ).fetchall()
            return [self._row_to_doc(r) for r in rows]

    def rename_document(self, doc_id: str, filename: str) -> bool:
        now = _utc_now()
        with self._lock:
            row = self._conn.execute(
                "SELECT meta_json FROM documents WHERE doc_id = ?", (doc_id,)
            ).fetchone()
            if row is None:
                return False
            meta = json.loads(row["meta_json"]) if row["meta_json"] else {}
            if isinstance(meta.get("source"), dict):
                meta["source"]["filename"] = filename
            self._conn.execute(
                "UPDATE documents SET filename = ?, meta_json = ?, updated_at = ? WHERE doc_id = ?",
                (filename, json.dumps(meta, ensure_ascii=False), now, doc_id),
            )
            self._conn.commit()
            return True

    def delete_document(self, doc_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM documents WHERE doc_id = ?", (doc_id,))
            self._conn.commit()
            return cur.rowcount > 0

    @staticmethod
    def _row_to_doc(row: sqlite3.Row) -> dict[str, Any]:
        meta = json.loads(row["meta_json"]) if row["meta_json"] else {}
        return {
            "doc_id": row["doc_id"],
            "filename": row["filename"],
            "file_type": row["file_type"],
            "sha256": row["sha256"],
            "page_count": row["page_count"],
            "status": row["status"],
            "meta": meta,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    # ------------------------------------------------------------------
    # Layouts
    # ------------------------------------------------------------------

    def save_layout(
        self,
        *,
        layout_id: str,
        doc_id: str,
        writer_id: str,
        cache_key: str,
        config_dict: dict[str, Any],
        page_count: int,
        summary_pages: list[dict[str, Any]],
        batch: dict[str, Any] | None = None,
    ) -> None:
        now = _utc_now()
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO layouts
                    (layout_id, doc_id, writer_id, cache_key, config_json, page_count, summary_json, created_at,
                     batch_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    layout_id,
                    doc_id,
                    writer_id,
                    cache_key,
                    json.dumps(config_dict, ensure_ascii=False),
                    page_count,
                    json.dumps(summary_pages, ensure_ascii=False),
                    now,
                    json.dumps(batch, ensure_ascii=False) if batch is not None else None,
                ),
            )
            self._conn.commit()

    def get_layout(self, layout_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM layouts WHERE layout_id = ?", (layout_id,)
            ).fetchone()
            if row is None:
                return None
            return self._row_to_layout(row)

    def find_layout_by_cache_key(self, cache_key: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM layouts WHERE cache_key = ? AND files_state IS NULL ORDER BY created_at DESC LIMIT 1",
                (cache_key,),
            ).fetchone()
            if row is None:
                return None
            return self._row_to_layout(row)

    def use_layout(self, layout_id: str) -> bool:
        """Note that a layout is in use, so it is not cleaned up. False if its files are gone already."""
        with self._lock:
            row = self._conn.execute(
                "SELECT last_used_at, files_state FROM layouts WHERE layout_id = ?", (layout_id,)
            ).fetchone()
            if row is None:
                return True  # not stored yet, or unknown: for the caller to find out
            if row["files_state"] is not None:
                return False
            recently = (datetime.now(timezone.utc) - _LAYOUT_USE_RESOLUTION).strftime("%Y-%m-%dT%H:%M:%SZ")
            if row["last_used_at"] is None or row["last_used_at"] < recently:
                self._conn.execute(
                    "UPDATE layouts SET last_used_at = ? WHERE layout_id = ?", (_utc_now(), layout_id)
                )
                self._conn.commit()
            return True

    def list_removable_layouts(self, *, keep_recent: int, unused_since: str) -> list[str]:
        """Layouts whose removal was cut short, and those that no job or recent use needs, oldest first."""
        with self._lock:
            unfinished = self._conn.execute(
                "SELECT layout_id FROM layouts WHERE files_state = 'removing'"
            ).fetchall()
            unused = self._conn.execute(
                f"SELECT layout_id FROM layouts WHERE {_REMOVABLE_LAYOUT} ORDER BY {_LAST_USED}",
                (unused_since, keep_recent),
            ).fetchall()
        return [row["layout_id"] for row in (*unfinished, *unused)]

    def get_layout_source(self, layout_id: str) -> dict[str, Any] | None:
        """What a layout was made from; None if a newer version stored something else with it."""
        with self._lock:
            row = self._conn.execute(
                """
                SELECT layouts.*, documents.filename AS current_document_name
                FROM layouts LEFT JOIN documents ON documents.doc_id = layouts.doc_id
                WHERE layout_id = ?
                """,
                (layout_id,),
            ).fetchone()
        if row is None:
            return None
        own = _LAYOUT_COLUMNS | {"current_document_name"}
        source = dict(row)
        return source if all(value is None for name, value in source.items() if name not in own) else None

    def mark_layout_removed(self, layout_id: str, *, keep_recent: int, unused_since: str) -> bool:
        """Withdraw a layout before its files are deleted; False if something needs it after all."""
        with self._lock:
            cursor = self._conn.execute(
                f"""
                UPDATE layouts SET files_state = 'removing', summary_json = '[]'
                WHERE layout_id = ? AND {_REMOVABLE_LAYOUT}
                """,
                (layout_id, unused_since, keep_recent),
            )
            self._conn.commit()
            return cursor.rowcount == 1

    def finish_layout_removal(self, layout_id: str) -> None:
        with self._lock:
            self._conn.execute("UPDATE layouts SET files_state = 'removed' WHERE layout_id = ?", (layout_id,))
            self._conn.commit()

    @staticmethod
    def _row_to_layout(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "layout_id": row["layout_id"],
            "doc_id": row["doc_id"],
            "writer_id": row["writer_id"],
            "cache_key": row["cache_key"],
            "config": json.loads(row["config_json"]),
            "page_count": row["page_count"],
            "pages": json.loads(row["summary_json"]),
            "created_at": row["created_at"],
            "batch": json.loads(row["batch_json"]) if row["batch_json"] else None,
        }

    # ------------------------------------------------------------------
    # Jobs & Checkpoints
    # ------------------------------------------------------------------

    def create_job(
        self,
        *,
        job_id: str,
        layout_id: str,
        profile_id: str,
        state: str,
        page_indices: list[int],
        current_page_index: int = 0,
        duplex: bool = False,
        aligned: bool = False,
        document_name: str | None = None,
        writer_name: str | None = None,
        recovered_from: str | None = None,
        selection: list[int] | None = None,
    ) -> None:
        now = _utc_now()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO jobs
                    (job_id, layout_id, profile_id, state, page_indices_json, duplex,
                     current_page_index, last_stroke_index, last_line_acked,
                     created_at, updated_at, aligned, document_name, writer_name, recovered_from,
                     selection_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    layout_id,
                    profile_id,
                    state,
                    json.dumps(page_indices),
                    int(duplex),
                    current_page_index,
                    now,
                    now,
                    int(aligned),
                    document_name,
                    writer_name,
                    recovered_from,
                    json.dumps(selection) if selection is not None else None,
                ),
            )
            self._conn.commit()

    def update_job(
        self,
        job_id: str,
        *,
        state: str | None = None,
        current_page_index: int | None = None,
        last_stroke_index: int | None = None,
        last_line_acked: int | None = None,
        saved_wpos: dict[str, float] | None = None,
        progress: dict[str, Any] | None = None,
        error_message: str | None = None,
    ) -> None:
        sets: list[str] = ["updated_at = ?"]
        params: list[Any] = [_utc_now()]
        if state is not None:
            sets.append("state = ?")
            params.append(state)
        if current_page_index is not None:
            sets.append("current_page_index = ?")
            params.append(current_page_index)
        if last_stroke_index is not None:
            sets.append("last_stroke_index = ?")
            params.append(last_stroke_index)
        if last_line_acked is not None:
            sets.append("last_line_acked = ?")
            params.append(last_line_acked)
        if saved_wpos is not None:
            sets.append("saved_wpos_json = ?")
            params.append(json.dumps(saved_wpos))
        if progress is not None:
            sets.append("progress_json = ?")
            params.append(json.dumps(progress))
        if error_message is not None:
            sets.append("error_message = ?")
            params.append(error_message)
        params.append(job_id)

        with self._lock:
            self._conn.execute(
                f"UPDATE jobs SET {', '.join(sets)} WHERE job_id = ?",
                params,
            )
            self._conn.commit()

    def get_latest_job_id(self) -> str | None:
        with self._lock:
            row = self._conn.execute("SELECT job_id FROM jobs ORDER BY rowid DESC LIMIT 1").fetchone()
            return str(row["job_id"]) if row is not None else None

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
            if row is None:
                return None
            return {
                "job_id": row["job_id"],
                "layout_id": row["layout_id"],
                "profile_id": row["profile_id"],
                "job_state": row["state"],
                "page_indices": json.loads(row["page_indices_json"]),
                "duplex": bool(row["duplex"]),
                "current_page_index": row["current_page_index"],
                "last_stroke_index": row["last_stroke_index"],
                "last_line_acked": row["last_line_acked"],
                "saved_wpos": json.loads(row["saved_wpos_json"]) if row["saved_wpos_json"] else None,
                "progress": json.loads(row["progress_json"]) if row["progress_json"] else None,
                "error_message": row["error_message"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "aligned": bool(row["aligned"]),
                "selection": json.loads(row["selection_json"]) if row["selection_json"] else None,
                "recovered_from": row["recovered_from"],
            }

    # Joined by hand: layouts and documents may be gone, and their large JSON columns are not needed.
    _HISTORY_SELECT = """
        SELECT j.*,
               l.doc_id, l.writer_id, l.cache_key,
               l.config_json AS layout_config_json, l.page_count AS layout_page_count,
               l.batch_json,
               d.filename AS current_document_name,
               c.page_index AS checkpoint_page, c.stroke_index AS checkpoint_stroke,
               (SELECT n.job_id FROM jobs n WHERE n.recovered_from = j.job_id
                ORDER BY n.rowid DESC LIMIT 1) AS continued_by
        FROM jobs j
        LEFT JOIN layouts l ON l.layout_id = j.layout_id
        LEFT JOIN documents d ON d.doc_id = l.doc_id
        LEFT JOIN job_checkpoints c ON c.checkpoint_id =
            (SELECT MAX(checkpoint_id) FROM job_checkpoints WHERE job_id = j.job_id)
    """

    def list_job_history(self, *, limit: int, offset: int = 0) -> tuple[list[dict[str, Any]], int]:
        """Jobs from newest to oldest with what is still known about their content, and the total."""
        with self._lock:
            total = self._conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
            rows = self._conn.execute(
                f"{self._HISTORY_SELECT} ORDER BY j.rowid DESC LIMIT ? OFFSET ?", (limit, offset)
            ).fetchall()
            return [self._row_to_history(row) for row in rows], int(total)

    def get_job_history_row(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(f"{self._HISTORY_SELECT} WHERE j.job_id = ?", (job_id,)).fetchone()
            return self._row_to_history(row) if row is not None else None

    @staticmethod
    def _row_to_history(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["job_state"] = item.pop("state")
        item["page_indices"] = json.loads(item.pop("page_indices_json"))
        selection = item.pop("selection_json")
        item["selection"] = json.loads(selection) if selection else None
        batch = item.pop("batch_json")
        item["batch"] = json.loads(batch) if batch else None
        progress = item.pop("progress_json")
        item["progress"] = json.loads(progress) if progress else None
        return item

    def save_checkpoint(
        self,
        *,
        job_id: str,
        page_index: int,
        stroke_index: int,
        line_acked: int,
        wpos: dict[str, float] | None = None,
    ) -> None:
        now = _utc_now()
        wpos_json = json.dumps(wpos) if wpos is not None else None
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO job_checkpoints
                    (job_id, page_index, stroke_index, line_acked, wpos_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (job_id, page_index, stroke_index, line_acked, wpos_json, now),
            )
            self._conn.execute(
                """
                UPDATE jobs SET
                    current_page_index = ?,
                    last_stroke_index = ?,
                    last_line_acked = ?,
                    saved_wpos_json = COALESCE(?, saved_wpos_json),
                    updated_at = ?
                WHERE job_id = ?
                """,
                (page_index, stroke_index, line_acked, wpos_json, now, job_id),
            )
            self._conn.commit()

    def delete_superseded_checkpoints(self, limit: int = 500) -> int:
        """Delete some breakpoints that have a later one of the same job; only the last is ever used."""
        with self._lock:
            cursor = self._conn.execute(
                """
                DELETE FROM job_checkpoints WHERE checkpoint_id IN (
                    SELECT old.checkpoint_id FROM job_checkpoints AS old
                    WHERE EXISTS (
                        SELECT 1 FROM job_checkpoints AS later
                        WHERE later.job_id = old.job_id AND later.checkpoint_id > old.checkpoint_id
                    )
                    LIMIT ?
                )
                """,
                (limit,),
            )
            self._conn.commit()
            return cursor.rowcount

    def get_latest_checkpoint(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM job_checkpoints
                WHERE job_id = ?
                ORDER BY checkpoint_id DESC LIMIT 1
                """,
                (job_id,),
            ).fetchone()
            if row is None:
                return None
            return {
                "checkpoint_id": row["checkpoint_id"],
                "job_id": row["job_id"],
                "page_index": row["page_index"],
                "stroke_index": row["stroke_index"],
                "line_acked": row["line_acked"],
                "wpos": json.loads(row["wpos_json"]) if row["wpos_json"] else None,
                "created_at": row["created_at"],
            }

    # ------------------------------------------------------------------
    # Writing queue
    # ------------------------------------------------------------------

    def add_queue_item(
        self, *, item_id: str, layout_id: str, page_indices: list[int], duplex: bool, document_name: str | None
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO write_queue
                    (item_id, position, layout_id, page_indices_json, duplex, document_name, added_at)
                VALUES (?, (SELECT COALESCE(MAX(position), 0) + 1 FROM write_queue), ?, ?, ?, ?, ?)
                """,
                (item_id, layout_id, json.dumps(page_indices), int(duplex), document_name, _utc_now()),
            )
            self._conn.commit()

    def list_queue(self) -> list[dict[str, Any]]:
        """Queue items in writing order, each with the last job that worked on it and its state."""
        with self._lock:
            rows = self._conn.execute("SELECT * FROM write_queue ORDER BY position").fetchall()
            items = []
            for row in rows:
                job_id, state = row["job_id"], None
                while job_id is not None:
                    job = self._conn.execute("SELECT state FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
                    if job is None:
                        job_id = None  # It never got as far as starting.
                        break
                    state = job["state"]
                    following = self._conn.execute(
                        "SELECT job_id FROM jobs WHERE recovered_from = ? ORDER BY rowid DESC LIMIT 1", (job_id,)
                    ).fetchone()
                    if following is None:
                        break
                    job_id = following["job_id"]
                items.append(
                    {
                        "item_id": row["item_id"],
                        "layout_id": row["layout_id"],
                        "page_indices": json.loads(row["page_indices_json"]),
                        "duplex": bool(row["duplex"]),
                        "document_name": row["document_name"],
                        "job_id": job_id,
                        "job_state": state,
                    }
                )
            return items

    def set_queue_job(self, item_id: str, job_id: str | None) -> None:
        with self._lock:
            self._conn.execute("UPDATE write_queue SET job_id = ? WHERE item_id = ?", (job_id, item_id))
            self._conn.commit()

    def reorder_queue(self, item_ids: list[str]) -> None:
        """Give these items the places they hold together, in the order given."""
        marks = ", ".join("?" * len(item_ids))
        with self._lock:
            places = self._conn.execute(
                f"SELECT position FROM write_queue WHERE item_id IN ({marks}) ORDER BY position", item_ids
            ).fetchall()
            self._conn.executemany(
                "UPDATE write_queue SET position = ? WHERE item_id = ?",
                [(place["position"], item_id) for place, item_id in zip(places, item_ids, strict=True)],
            )
            self._conn.commit()

    def delete_queue_items(self, item_ids: list[str]) -> None:
        with self._lock:
            self._conn.executemany("DELETE FROM write_queue WHERE item_id = ?", [(i,) for i in item_ids])
            self._conn.commit()

    # ------------------------------------------------------------------
    # Tasks
    # ------------------------------------------------------------------

    def upsert_task(self, task: dict[str, Any]) -> None:
        now = _utc_now()
        result_json = (
            json.dumps(task["result"], ensure_ascii=False)
            if task.get("result") is not None
            else None
        )
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO tasks
                    (task_id, kind, state, stage, pct, page, page_count, message,
                     result_json, error_text, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    state = excluded.state,
                    stage = excluded.stage,
                    pct = excluded.pct,
                    page = excluded.page,
                    page_count = excluded.page_count,
                    message = excluded.message,
                    result_json = excluded.result_json,
                    error_text = excluded.error_text,
                    updated_at = excluded.updated_at
                """,
                (
                    task["task_id"],
                    task["kind"],
                    task["state"],
                    task["stage"],
                    float(task.get("pct", 0.0)),
                    task.get("page"),
                    task.get("page_count"),
                    task.get("message", ""),
                    result_json,
                    task.get("error"),
                    now,
                    now,
                ),
            )
            self._conn.commit()

    def close_old_tasks(self, *, keep_days: int = 7) -> None:
        """At start: tasks cut off by the last exit will never finish, and old results are not asked for."""
        oldest = (datetime.now(timezone.utc) - timedelta(days=keep_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        reason = "程序在任务完成前退出，请重试"
        with self._lock:
            self._conn.execute(
                """
                UPDATE tasks SET state = 'failed', stage = 'failed', message = ?, error_text = ?, updated_at = ?
                WHERE state IN ('pending', 'running')
                """,
                (reason, reason, _utc_now()),
            )
            self._conn.execute("DELETE FROM tasks WHERE updated_at < ?", (oldest,))
            self._conn.execute("UPDATE documents SET status = 'failed' WHERE status = 'parsing'")
            self._conn.commit()

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
            if row is None:
                return None
            out: dict[str, Any] = {
                "task_id": row["task_id"],
                "kind": row["kind"],
                "state": row["state"],
                "stage": row["stage"],
                "pct": row["pct"],
                "message": row["message"],
            }
            if row["page"] is not None:
                out["page"] = row["page"]
            if row["page_count"] is not None:
                out["page_count"] = row["page_count"]
            if row["result_json"] is not None:
                out["result"] = json.loads(row["result_json"])
            if row["error_text"] is not None:
                out["error"] = row["error_text"]
            return out
