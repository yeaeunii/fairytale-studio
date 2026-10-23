import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .models import ProjectDocument


class Conflict(Exception):
    pass


class Database:
    def __init__(self, path: Path):
        self.path = path
        with self.connect() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > 2:
                raise RuntimeError("이 프로그램보다 새로운 DB 버전입니다.")
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
            db.executescript(Path(__file__).with_name("studio.sql").read_text(encoding="utf-8"))

    def setting(self, key, default=None):
        with self.connect() as db:
            row = db.execute("SELECT value_json FROM settings WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set_setting(self, key, value):
        with self.connect() as db:
            db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json", (key, json.dumps(value, ensure_ascii=False)))

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def list(self):
        with self.connect() as db:
            rows = db.execute("SELECT project_id, document_json, revision, updated_at FROM projects ORDER BY updated_at DESC").fetchall()
        result = []
        for row in rows:
            doc = json.loads(row["document_json"])
            source = next(item for item in doc["localized_content"] if item["language_code"] == doc["source_language"])
            result.append({"project_id": row["project_id"], "title": source["title"], "languages": [item["language_code"] for item in doc["localized_content"]], "scene_count": len(doc["scenes"]), "revision": row["revision"], "updated_at": row["updated_at"]})
        return result

    def get(self, project_id: str):
        with self.connect() as db:
            row = db.execute("SELECT * FROM projects WHERE project_id=?", (project_id,)).fetchone()
        if row is None:
            return None
        return {"document": json.loads(row["document_json"]), "revision": row["revision"], "updated_at": row["updated_at"]}

    def save(self, document: ProjectDocument, revision: int | None = None):
        doc = document.model_dump()
        pid = document.project_id
        now = datetime.now(timezone.utc).isoformat()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT revision FROM projects WHERE project_id=?", (pid,)).fetchone()
            if revision is None and row is not None:
                raise Conflict("같은 프로젝트 ID가 있습니다. 가져오기는 기존 프로젝트를 덮어쓰지 않습니다.")
            if revision is not None and (row is None or row["revision"] != revision):
                raise Conflict("프로젝트가 변경되었습니다. 새로고침 후 다시 저장하세요.")
            new_revision = 1 if row is None else revision + 1
            encoded = json.dumps(doc, ensure_ascii=False)
            if row is None:
                db.execute("INSERT INTO projects VALUES(?,?,?,?,?,?)", (pid, document.source_language, encoded, new_revision, now, now))
            else:
                db.execute("UPDATE projects SET source_language=?,document_json=?,revision=?,updated_at=? WHERE project_id=?", (document.source_language, encoded, new_revision, now, pid))
            for table in ("dialogues", "voice_bindings", "project_languages", "scenes", "characters"):
                db.execute(f"DELETE FROM {table} WHERE project_id=?", (pid,))
            for item in document.characters:
                db.execute("INSERT INTO characters VALUES(?,?,?,?)", (pid, item.character_id, item.name, item.role))
            for item in document.scenes:
                db.execute("INSERT INTO scenes VALUES(?,?,?,?)", (pid, item.scene_id, item.order, item.image_path))
            for localized in document.localized_content:
                lang = localized.language_code
                db.execute("INSERT INTO project_languages VALUES(?,?,?,?)", (pid, lang, localized.title, localized.description))
                for binding in localized.voice_bindings:
                    db.execute("INSERT INTO voice_bindings VALUES(?,?,?,?)", (pid, lang, binding.speaker_id, binding.voice_profile_id))
                for scene in localized.scenes:
                    for position, line in enumerate(scene.dialogues):
                        db.execute("INSERT INTO dialogues VALUES(?,?,?,?,?,?,?)", (pid, lang, line.dialogue_id, scene.scene_id, line.speaker_id, position, line.model_dump_json()))
        return {"document": doc, "revision": new_revision, "updated_at": now}
