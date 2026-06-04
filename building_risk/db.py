from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from building_risk.models import Defect, DocumentClassification, Page, RiskAssessment


class Database:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection

    def initialize(self) -> None:
        with self.connect() as connection:
            connection.executescript(
                """
                PRAGMA foreign_keys = ON;
                CREATE TABLE IF NOT EXISTS reports (
                    id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    suitability TEXT NOT NULL DEFAULT 'uncertain',
                    suitability_reason TEXT NOT NULL DEFAULT '',
                    media_type TEXT NOT NULL DEFAULT '',
                    original_content BLOB,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS report_pages (
                    id INTEGER PRIMARY KEY,
                    report_id INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
                    page_number INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    summary TEXT,
                    UNIQUE(report_id, page_number)
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS report_pages_fts USING fts5(
                    text, report_id UNINDEXED, page_number UNINDEXED
                );
                CREATE TABLE IF NOT EXISTS defects (
                    id INTEGER PRIMARY KEY,
                    report_id INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
                    category TEXT NOT NULL,
                    description TEXT NOT NULL,
                    location TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    recommended_action TEXT NOT NULL,
                    source_page INTEGER NOT NULL,
                    source_quote TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    review_status TEXT NOT NULL DEFAULT 'unreviewed'
                );
                CREATE TABLE IF NOT EXISTS risk_assessments (
                    report_id INTEGER PRIMARY KEY REFERENCES reports(id) ON DELETE CASCADE,
                    score INTEGER NOT NULL,
                    priority TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    reasons_json TEXT NOT NULL
                );
                """
            )
            self._ensure_report_classification_columns(connection)
            self._ensure_original_file_columns(connection)
            self._ensure_page_summary_column(connection)

    def _ensure_report_classification_columns(
        self, connection: sqlite3.Connection
    ) -> None:
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(reports)").fetchall()
        }
        if "suitability" not in columns:
            connection.execute(
                "ALTER TABLE reports ADD COLUMN suitability TEXT NOT NULL "
                "DEFAULT 'uncertain'"
            )
        if "suitability_reason" not in columns:
            connection.execute(
                "ALTER TABLE reports ADD COLUMN suitability_reason TEXT NOT NULL "
                "DEFAULT ''"
            )

    def _ensure_original_file_columns(self, connection: sqlite3.Connection) -> None:
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(reports)").fetchall()
        }
        if "media_type" not in columns:
            connection.execute(
                "ALTER TABLE reports ADD COLUMN media_type TEXT NOT NULL DEFAULT ''"
            )
        if "original_content" not in columns:
            connection.execute("ALTER TABLE reports ADD COLUMN original_content BLOB")

    def _ensure_page_summary_column(self, connection: sqlite3.Connection) -> None:
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(report_pages)").fetchall()
        }
        if "summary" not in columns:
            connection.execute("ALTER TABLE report_pages ADD COLUMN summary TEXT")

    def create_report(
        self,
        name: str,
        pages: list[Page],
        classification: DocumentClassification | None = None,
        original_content: bytes | None = None,
        media_type: str = "",
    ) -> int:
        classification = classification or DocumentClassification(
            suitability="uncertain", reason=""
        )
        with self.connect() as connection:
            cursor = connection.execute(
                "INSERT INTO reports("
                "name, suitability, suitability_reason, media_type, original_content"
                ") VALUES (?, ?, ?, ?, ?)",
                (
                    name,
                    classification.suitability,
                    classification.reason,
                    media_type,
                    original_content,
                ),
            )
            report_id = int(cursor.lastrowid)
            for page in pages:
                connection.execute(
                    "INSERT INTO report_pages(report_id, page_number, text) VALUES (?, ?, ?)",
                    (report_id, page.page_number, page.text),
                )
                connection.execute(
                    "INSERT INTO report_pages_fts(text, report_id, page_number) VALUES (?, ?, ?)",
                    (page.text, report_id, page.page_number),
                )
        return report_id

    def replace_defects(self, report_id: int, defects: list[Defect]) -> None:
        with self.connect() as connection:
            connection.execute("DELETE FROM defects WHERE report_id = ?", (report_id,))
            connection.executemany(
                """
                INSERT INTO defects(
                    report_id, category, description, location, severity,
                    recommended_action, source_page, source_quote, confidence
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        report_id,
                        defect.category,
                        defect.description,
                        defect.location,
                        defect.severity,
                        defect.recommended_action,
                        defect.source_page,
                        defect.source_quote,
                        defect.confidence,
                    )
                    for defect in defects
                ],
            )

    def save_assessment(self, report_id: int, assessment: RiskAssessment) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT OR REPLACE INTO risk_assessments(
                    report_id, score, priority, summary, reasons_json
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    report_id,
                    assessment.score,
                    assessment.priority,
                    assessment.summary,
                    json.dumps(assessment.reasons),
                ),
            )

    def list_reports(self) -> list[sqlite3.Row]:
        with self.connect() as connection:
            return connection.execute(
                "SELECT * FROM reports ORDER BY created_at DESC, id DESC"
            ).fetchall()

    def get_report(self, report_id: int) -> sqlite3.Row:
        with self.connect() as connection:
            return connection.execute(
                "SELECT * FROM reports WHERE id = ?", (report_id,)
            ).fetchone()

    def update_report_classification(
        self, report_id: int, classification: DocumentClassification
    ) -> None:
        with self.connect() as connection:
            connection.execute(
                "UPDATE reports SET suitability = ?, suitability_reason = ? "
                "WHERE id = ?",
                (classification.suitability, classification.reason, report_id),
            )

    def update_report_original_file(
        self, report_id: int, original_content: bytes, media_type: str
    ) -> None:
        with self.connect() as connection:
            connection.execute(
                "UPDATE reports SET original_content = ?, media_type = ? WHERE id = ?",
                (original_content, media_type, report_id),
            )

    def list_pages(self, report_id: int) -> list[sqlite3.Row]:
        with self.connect() as connection:
            return connection.execute(
                "SELECT * FROM report_pages WHERE report_id = ? ORDER BY page_number",
                (report_id,),
            ).fetchall()

    def save_page_summary(self, page_id: int, summary: str) -> None:
        with self.connect() as connection:
            connection.execute(
                "UPDATE report_pages SET summary = ? WHERE id = ?", (summary, page_id)
            )

    def list_defects(self, report_id: int) -> list[sqlite3.Row]:
        with self.connect() as connection:
            return connection.execute(
                "SELECT * FROM defects WHERE report_id = ? ORDER BY "
                "CASE severity WHEN 'critical' THEN 1 WHEN 'high' THEN 2 "
                "WHEN 'medium' THEN 3 ELSE 4 END, id",
                (report_id,),
            ).fetchall()

    def get_assessment(self, report_id: int) -> dict | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT * FROM risk_assessments WHERE report_id = ?", (report_id,)
            ).fetchone()
        if not row:
            return None
        result = dict(row)
        result["reasons"] = json.loads(result.pop("reasons_json"))
        return result

    def update_review_status(self, defect_id: int, status: str) -> None:
        if status not in {"unreviewed", "confirmed", "rejected"}:
            raise ValueError("Invalid review status")
        with self.connect() as connection:
            connection.execute(
                "UPDATE defects SET review_status = ? WHERE id = ?", (status, defect_id)
            )

    def search_pages(self, report_id: int, query: str, limit: int = 4) -> list[sqlite3.Row]:
        terms = [term for term in query.replace("?", "").split() if len(term) > 2]
        fts_query = " OR ".join(f'"{term}"' for term in terms)
        if not fts_query:
            return self.list_pages(report_id)[:limit]
        with self.connect() as connection:
            return connection.execute(
                """
                SELECT page_number, text
                FROM report_pages_fts
                WHERE report_pages_fts MATCH ? AND report_id = ?
                ORDER BY rank
                LIMIT ?
                """,
                (fts_query, report_id, limit),
            ).fetchall()
