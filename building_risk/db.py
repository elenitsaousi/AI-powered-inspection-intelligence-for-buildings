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
                    building_name TEXT NOT NULL DEFAULT '',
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
                    estimated_cost REAL,
                    cost_type TEXT NOT NULL DEFAULT 'not_stated',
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
            self._ensure_building_name_column(connection)
            self._ensure_original_file_columns(connection)
            self._ensure_page_summary_column(connection)
            self._ensure_defect_cost_columns(connection)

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

    def _ensure_building_name_column(self, connection: sqlite3.Connection) -> None:
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(reports)").fetchall()
        }
        if "building_name" not in columns:
            connection.execute(
                "ALTER TABLE reports ADD COLUMN building_name TEXT NOT NULL DEFAULT ''"
            )
        connection.execute(
            "UPDATE reports SET building_name = name WHERE building_name = ''"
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

    def _ensure_defect_cost_columns(self, connection: sqlite3.Connection) -> None:
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(defects)").fetchall()
        }
        if "estimated_cost" not in columns:
            connection.execute("ALTER TABLE defects ADD COLUMN estimated_cost REAL")
        if "cost_type" not in columns:
            connection.execute(
                "ALTER TABLE defects ADD COLUMN cost_type TEXT NOT NULL "
                "DEFAULT 'not_stated'"
            )

    def create_report(
        self,
        name: str,
        pages: list[Page],
        classification: DocumentClassification | None = None,
        original_content: bytes | None = None,
        media_type: str = "",
        building_name: str = "",
    ) -> int:
        classification = classification or DocumentClassification(
            suitability="uncertain", reason=""
        )
        with self.connect() as connection:
            cursor = connection.execute(
                "INSERT INTO reports("
                "name, building_name, suitability, suitability_reason, media_type, "
                "original_content"
                ") VALUES (?, ?, ?, ?, ?, ?)",
                (
                    name,
                    building_name or Path(name).stem,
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
                    recommended_action, source_page, source_quote, confidence,
                    estimated_cost, cost_type
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                        defect.estimated_cost,
                        defect.cost_type,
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

    def portfolio_overview(self) -> dict[str, int]:
        with self.connect() as connection:
            row = connection.execute(
                """
                SELECT
                    COUNT(DISTINCT r.id) AS reports,
                    COUNT(DISTINCT r.building_name) AS buildings,
                    COUNT(DISTINCT CASE
                        WHEN d.review_status != 'rejected' THEN d.id END
                    ) AS open_findings,
                    COUNT(DISTINCT CASE
                        WHEN d.review_status != 'rejected'
                        AND d.severity IN ('high', 'critical') THEN d.id END
                    ) AS urgent_findings
                FROM reports r
                LEFT JOIN defects d ON d.report_id = r.id
                WHERE r.suitability != 'out_of_scope'
                """
            ).fetchone()
        return dict(row)

    def portfolio_building_ranking(self) -> list[sqlite3.Row]:
        with self.connect() as connection:
            return connection.execute(
                """
                SELECT
                    r.building_name,
                    COUNT(DISTINCT r.id) AS reports,
                    MAX(COALESCE(a.score, 0)) AS risk_score,
                    COUNT(DISTINCT CASE
                        WHEN d.review_status != 'rejected' THEN d.id END
                    ) AS open_findings,
                    COUNT(DISTINCT CASE
                        WHEN d.review_status != 'rejected'
                        AND d.severity IN ('high', 'critical') THEN d.id END
                    ) AS urgent_findings
                FROM reports r
                LEFT JOIN risk_assessments a ON a.report_id = r.id
                LEFT JOIN defects d ON d.report_id = r.id
                WHERE r.suitability != 'out_of_scope'
                GROUP BY r.building_name
                ORDER BY risk_score DESC, urgent_findings DESC, r.building_name
                """
            ).fetchall()

    def portfolio_common_defects(self) -> list[sqlite3.Row]:
        with self.connect() as connection:
            return connection.execute(
                """
                SELECT
                    d.category,
                    COUNT(*) AS findings,
                    COUNT(DISTINCT r.building_name) AS buildings
                FROM defects d
                JOIN reports r ON r.id = d.report_id
                WHERE d.review_status != 'rejected'
                AND r.suitability != 'out_of_scope'
                GROUP BY d.category
                ORDER BY findings DESC, d.category
                """
            ).fetchall()

    def portfolio_signal_counts(self) -> dict[str, int]:
        with self.connect() as connection:
            row = connection.execute(
                """
                SELECT
                    COUNT(CASE WHEN d.category IN (
                        'structural_crack', 'corrosion', 'concrete_spalling'
                    ) THEN 1 END) AS structural,
                    COUNT(CASE WHEN d.category = 'water_ingress' THEN 1 END) AS water,
                    COUNT(CASE WHEN d.category = 'fire_safety' THEN 1 END) AS fire
                FROM defects d
                JOIN reports r ON r.id = d.report_id
                WHERE d.review_status != 'rejected'
                AND r.suitability != 'out_of_scope'
                """
            ).fetchone()
        return dict(row)

    def portfolio_search_reports(self, query: str, limit: int = 20) -> list[sqlite3.Row]:
        terms = [term for term in query.replace("?", "").split() if len(term) > 2]
        fts_query = " OR ".join(f'"{term}"' for term in terms)
        if not fts_query:
            return []
        with self.connect() as connection:
            return connection.execute(
                """
                SELECT DISTINCT r.id, r.building_name, r.name
                FROM report_pages_fts f
                JOIN reports r ON r.id = f.report_id
                WHERE report_pages_fts MATCH ?
                AND r.suitability != 'out_of_scope'
                ORDER BY r.building_name, r.name
                LIMIT ?
                """,
                (fts_query, limit),
            ).fetchall()
