import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from backend.schemas.intelligence import ProblemSpec
from backend.services.intelligence import next_question


class Store:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.database = self.root / "projects.sqlite3"

    @contextmanager
    def connection(self):
        conn = sqlite3.connect(self.database, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def setup(self):
        self.root.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY, title TEXT NOT NULL, topic TEXT NOT NULL,
                prompt TEXT NOT NULL, created_at TEXT NOT NULL, settings TEXT NOT NULL,
                attachments TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
                phase TEXT NOT NULL DEFAULT 'draft', stage INTEGER NOT NULL DEFAULT 0,
                error TEXT, explanation TEXT, video_key TEXT, video_seconds REAL, interpretation TEXT
            )""")
            columns = {column["name"] for column in db.execute("PRAGMA table_info(projects)")}
            if "interpretation" not in columns:
                db.execute("ALTER TABLE projects ADD COLUMN interpretation TEXT")
            if "educational_package" not in columns:
                db.execute("ALTER TABLE projects ADD COLUMN educational_package TEXT")
            db.execute("""UPDATE projects SET status = 'failed', error = ?
                          WHERE status = 'processing'""",
                       ("Se interrumpió el procesamiento. Puedes volver a intentarlo.",))

    def folder(self, project_id: str) -> Path:
        return self.root / str(UUID(project_id))

    def insert(self, project_id, title, prompt, settings, attachments):
        with self.connection() as db:
            db.execute("""INSERT INTO projects
                (id, title, topic, prompt, created_at, settings, attachments)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                       (project_id, title, "Por identificar", prompt, datetime.now(UTC).isoformat(),
                        json.dumps(settings, ensure_ascii=False), json.dumps(attachments, ensure_ascii=False)))

    def list(self):
        with self.connection() as db:
            return db.execute("""SELECT id, title, topic, created_at, settings, status, phase, stage, error,
                               video_key, video_seconds, interpretation,
                               educational_package IS NOT NULL AS has_package
                               FROM projects ORDER BY created_at DESC""").fetchall()

    def get(self, project_id):
        with self.connection() as db:
            return db.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()

    def claim(self, project_id, action):
        with self.connection() as db:
            return db.execute("""UPDATE projects SET status = 'processing', phase = ?, error = NULL,
                stage = CASE WHEN status = 'completed' THEN 3 ELSE stage END
                WHERE id = ? AND (
                    (status = 'failed' AND phase = ?) OR
                    (status = 'pending' AND (phase, ?) IN (('draft','prepare'), ('script','voice'), ('narration','render'))) OR
                    (status = 'completed' AND ? = 'render')
                )""", (action, project_id, action, action, action)).rowcount == 1

    def progress(self, project_id, stage):
        with self.connection() as db:
            db.execute("UPDATE projects SET stage = ? WHERE id = ?", (stage, project_id))

    def interpreted(self, project_id, spec):
        with self.connection() as db:
            db.execute("UPDATE projects SET interpretation = ? WHERE id = ?", (spec.model_dump_json(), project_id))

    def wait_for_answer(self, project_id):
        with self.connection() as db:
            db.execute("""UPDATE projects SET status = 'pending', phase = 'clarification', stage = 0
                          WHERE id = ?""", (project_id,))

    def resume(self, project_id, original, updated):
        with self.connection() as db:
            return db.execute("""UPDATE projects SET status = 'processing', phase = 'prepare', interpretation = ?, error = NULL
                WHERE id = ? AND status = 'pending' AND phase = 'clarification' AND interpretation = ?""",
                (updated.model_dump_json(), project_id, original)).rowcount == 1

    def prepared(self, project_id, explanation, package):
        with self.connection() as db:
            db.execute("""UPDATE projects SET status = 'pending', phase = 'script', stage = 3,
                topic = 'Tiro parabólico', title = ?, explanation = ?, educational_package = ? WHERE id = ?""",
                       (f"Tiro parabólico · {explanation['launch']}",
                        json.dumps(explanation, ensure_ascii=False, allow_nan=False), package.model_dump_json(), project_id))

    def narrated(self, project_id):
        with self.connection() as db:
            db.execute("UPDATE projects SET status = 'pending', phase = 'narration' WHERE id = ?", (project_id,))

    def completed(self, project_id, key, seconds):
        with self.connection() as db:
            db.execute("""UPDATE projects SET status = 'completed', phase = 'complete', stage = 4,
                video_key = ?, video_seconds = ? WHERE id = ?""", (key, seconds, project_id))

    def failed(self, project_id, message):
        with self.connection() as db:
            db.execute("UPDATE projects SET status = 'failed', error = ? WHERE id = ?", (message, project_id))


def present(row, *, detail=False):
    record = dict(row)
    prefix = f"/api/projects/{row['id']}"
    has_video = bool(row["video_key"])
    clarification = None
    if row["phase"] == "clarification":
        clarification = next_question(ProblemSpec.model_validate_json(row["interpretation"]))
    if detail:
        record.update(
            attachments=json.loads(row["attachments"]),
            explanation=json.loads(row["explanation"]) if row["explanation"] else None,
            educational_package=json.loads(row["educational_package"]) if row["educational_package"] else None,
            has_package=bool(row["educational_package"]),
        )
    record.update(
        settings=json.loads(row["settings"]),
        clarification=clarification,
        video_url=f"{prefix}/video?v={row['video_key']}" if has_video else None,
        download_url=f"{prefix}/download" if has_video else None,
        narration_url=f"{prefix}/narration" if row["phase"] in {"narration", "render", "complete"} else None,
    )
    return record
