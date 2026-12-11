import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID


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
                error TEXT, explanation TEXT, video_key TEXT, video_seconds REAL
            )""")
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
            return db.execute("SELECT * FROM projects ORDER BY created_at DESC").fetchall()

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

    def prepared(self, project_id, explanation):
        with self.connection() as db:
            db.execute("""UPDATE projects SET status = 'pending', phase = 'script', stage = 3,
                topic = 'Tiro parabólico', title = ?, explanation = ? WHERE id = ?""",
                       (f"Tiro parabólico · {explanation['launch']}",
                        json.dumps(explanation, ensure_ascii=False), project_id))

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


def present(row):
    record = dict(row)
    prefix = f"/api/projects/{row['id']}"
    has_video = bool(row["video_key"])
    record.update(
        settings=json.loads(row["settings"]),
        attachments=json.loads(row["attachments"]),
        explanation=json.loads(row["explanation"]) if row["explanation"] else None,
        video_url=f"{prefix}/video?v={row['video_key']}" if has_video else None,
        download_url=f"{prefix}/download" if has_video else None,
        narration_url=f"{prefix}/narration" if row["phase"] in {"narration", "render", "complete"} else None,
    )
    return record
