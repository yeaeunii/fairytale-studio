import json
import os
from pathlib import Path
from uuid import uuid4

from .models import StorageSettings


def atomic_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def contained(root: Path, relative: str) -> Path:
    resolved_root = root.resolve()
    candidate = (resolved_root / relative).resolve()
    if not candidate.is_relative_to(resolved_root) or candidate == resolved_root:
        raise ValueError("허용된 폴더 밖의 경로입니다.")
    return candidate


class Storage:
    def __init__(self):
        # Bootstrap configuration must stay outside the movable data directory.
        config_home = Path(os.environ.get("FAIRYTALE_CONFIG_HOME", os.environ.get("LOCALAPPDATA", str(Path.home() / ".config"))))
        self.config_path = config_home / "FairyTale" / "settings.json"
        default = Path(os.environ.get("FAIRYTALE_DATA_ROOT", str(Path.home() / "Documents" / "FairyTale")))
        self.settings = StorageSettings(data_root=str(default), model_root=str(default / "models"))
        if self.config_path.exists():
            self.settings = StorageSettings.model_validate_json(self.config_path.read_text(encoding="utf-8"))
        self.data_root = self.checked_root(self.settings.data_root)
        self.model_root = self.checked_root(self.settings.model_root)
        self.prepare()

    @staticmethod
    def checked_root(value: str) -> Path:
        path = Path(value).expanduser()
        if not path.is_absolute() or str(path).startswith(("\\\\", "//")):
            raise ValueError("로컬 드라이브의 절대 경로를 입력하세요.")
        path = path.resolve()
        if path == Path(path.anchor) or (path.exists() and not path.is_dir()):
            raise ValueError("드라이브 루트나 파일은 저장 폴더로 지정할 수 없습니다.")
        return path

    def prepare(self):
        for directory in ("projects", "voices", "database"):
            contained(self.data_root, directory).mkdir(parents=True, exist_ok=True)
        self.model_root.mkdir(parents=True, exist_ok=True)

    def project_root(self, project_id: str) -> Path:
        # project_id also has a strict identifier constraint at the API boundary.
        return contained(contained(self.data_root, "projects"), project_id)

    def materialize(self, document: dict):
        root = self.project_root(document["project_id"])
        for directory in ("images", "music/shared"):
            contained(root, directory).mkdir(parents=True, exist_ok=True)
        for item in document["localized_content"]:
            for directory in ("audio", "music", "subtitles", "output"):
                contained(root, f"languages/{item['language_code']}/{directory}").mkdir(parents=True, exist_ok=True)
        atomic_json(contained(root, "project.json"), document)

    def save_next_start(self, settings: StorageSettings):
        data = self.checked_root(settings.data_root)
        models = self.checked_root(settings.model_root)
        # Existing data is never moved, overwritten, or deleted by changing settings.
        atomic_json(self.config_path, {"data_root": str(data), "model_root": str(models)})
        return {"restart_required": True, "message": "재시작 후 새 경로를 사용합니다. 기존 파일은 이동하지 않습니다. 기존 저장소를 선택하면 해당 프로젝트가 표시됩니다."}
