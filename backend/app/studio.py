import hashlib
import io
import json
import os
import shutil
import sys
import threading
import warnings
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageOps, UnidentifiedImageError

from . import media
from .models import ProjectDocument
from .storage import atomic_json, contained


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class Studio:
    def __init__(self, storage, db):
        self.storage, self.db = storage, db
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fairytale-worker")
        self.events = {}
        self.fish_auth = "unverified"
        self.lock = threading.RLock()
        with db.connect() as conn:
            conn.execute("UPDATE jobs SET status='failed',error='앱 종료로 중단된 작업입니다. 재시도하세요.' WHERE status IN ('queued','running')")

    def close(self):
        for event in self.events.values():
            event.set()
        self.executor.shutdown(wait=True, cancel_futures=True)

    def config(self):
        speech_python = Path(__file__).resolve().parents[1] / ".venv-tts" / "Scripts" / "python.exe"
        music_python = Path(__file__).resolve().parents[1] / ".venv-ace" / "Scripts" / "python.exe"
        default = {"speech_python": str(speech_python if speech_python.is_file() else sys.executable), "music_python": str(music_python if music_python.is_file() else sys.executable), "tts_model": str(self.storage.model_root / "Qwen3-TTS-12Hz-0.6B-Base"), "tts_custom_model": str(self.storage.model_root / "Qwen3-TTS-12Hz-0.6B-CustomVoice"), "tts_design_model": str(self.storage.model_root / "Qwen3-TTS-12Hz-1.7B-VoiceDesign"), "music_model": str(self.storage.model_root / "ACE-Step-1.5"), "device": "cpu", "music_provider": "local-ace", "default_narrators": {}}
        saved = self.db.setting("engines", {})
        config = {key: saved.get(key, value) for key, value in default.items()}
        config["device"] = "cpu"
        return config

    def music_ready(self, config=None):
        config = config or self.config()
        root = Path(config["music_model"])
        return Path(config["music_python"]).is_file() and all((root / name).is_file() and (root / name).stat().st_size > 1024 for name in (
            "acestep-v15-turbo/model.safetensors",
            "vae/diffusion_pytorch_model.safetensors",
            "Qwen3-Embedding-0.6B/model.safetensors",
            "acestep-5Hz-lm-1.7B/model.safetensors",
        ))

    def profiles(self):
        with self.db.connect() as conn:
            return [json.loads(row[0]) for row in conn.execute("SELECT metadata_json FROM voice_profiles ORDER BY rowid DESC")]

    def asset(self, asset_id):
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM studio_assets WHERE id=?", (asset_id,)).fetchone()
        if not row:
            raise ValueError("파일을 찾을 수 없습니다.")
        result = dict(row)
        result["metadata"] = json.loads(result.pop("metadata_json"))
        return result

    def path(self, asset):
        return contained(self.storage.data_root, asset["relative_path"])

    def assets(self, pid=None):
        with self.db.connect() as conn:
            if pid:
                rows = conn.execute("SELECT * FROM studio_assets WHERE project_id=? ORDER BY created_at DESC", (pid,)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM studio_assets WHERE project_id IS NULL ORDER BY created_at DESC").fetchall()
        return [{**dict(row), "metadata": json.loads(row["metadata_json"])} for row in rows]

    def register(self, path, kind, pid=None, metadata=None):
        path = path.resolve()
        relative = str(path.relative_to(self.storage.data_root.resolve()))
        asset_id = uuid4().hex
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        with self.db.connect() as conn:
            conn.execute("INSERT INTO studio_assets VALUES(?,?,?,?,?,?,?)", (asset_id, pid, kind, relative, sha, json.dumps(metadata or {}, ensure_ascii=False), now()))
        return self.asset(asset_id)

    def document(self, pid):
        record = self.db.get(pid)
        if not record:
            raise ValueError("프로젝트를 찾을 수 없습니다.")
        return record

    def save(self, doc, revision):
        validated = ProjectDocument.model_validate(doc)
        result = self.db.save(validated, revision)
        self.storage.materialize(result["document"])
        return result

    def store_image(self, pid, raw):
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            try:
                with Image.open(io.BytesIO(raw)) as image:
                    if image.format not in ("PNG", "JPEG", "WEBP") or image.width * image.height > 40_000_000:
                        raise ValueError("PNG/JPEG/WebP, 최대 4천만 픽셀 이미지만 지원합니다.")
                    converted = ImageOps.exif_transpose(image).convert("RGB")
                    converted.thumbnail((3840, 3840))
            except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
                raise ValueError("이미지를 읽을 수 없습니다. PNG/JPEG/WebP 파일인지 확인하세요.") from error
            filename = f"images/{uuid4().hex}.png"
            target = contained(self.storage.project_root(pid), filename)
            target.parent.mkdir(parents=True, exist_ok=True)
            converted.save(target, "PNG")
        return target, filename

    def image_library(self, pid, raw, filename=""):
        self.document(pid)
        target, _ = self.store_image(pid, raw)
        return self.register(target, "image", pid, {"library": True, "original_name": Path(filename).name[:255]})

    def delete_library_image(self, pid, asset_id):
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM studio_assets WHERE id=? AND project_id=?", (asset_id, pid)).fetchone()
            if not row or row["kind"] != "image" or not json.loads(row["metadata_json"]).get("library"):
                raise ValueError("보관함 이미지를 찾을 수 없습니다.")
            project = conn.execute("SELECT document_json FROM projects WHERE project_id=?", (pid,)).fetchone()
            if not project:
                raise ValueError("프로젝트를 찾을 수 없습니다.")
            path = self.path(dict(row))
            relative = path.relative_to(self.storage.project_root(pid)).as_posix()
            if any(scene["image_path"].replace("\\", "/") == relative for scene in json.loads(project["document_json"])["scenes"]):
                raise ValueError("씬에서 사용 중인 이미지는 삭제할 수 없습니다.")
            if conn.execute("SELECT 1 FROM studio_assets WHERE relative_path=? AND id<>?", (row["relative_path"], asset_id)).fetchone():
                raise ValueError("다른 항목과 공유 중인 이미지 파일은 삭제할 수 없습니다.")
            path.unlink(missing_ok=True)
            conn.execute("DELETE FROM studio_assets WHERE id=?", (asset_id,))

    def delete_music(self, pid, asset_id):
        doc = self.document(pid)["document"]
        if any(item.get("music_asset_id") == asset_id or any(scene.get("music_asset_id") == asset_id for scene in item["scenes"]) for item in doc["localized_content"]):
            raise ValueError("장면이나 영상 전체에 배치된 음악입니다. 먼저 배치를 해제하세요.")
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM studio_assets WHERE id=? AND project_id=? AND kind='music'", (asset_id, pid)).fetchone()
            if not row:
                raise ValueError("음악 파일을 찾을 수 없습니다.")
            if conn.execute("SELECT 1 FROM jobs WHERE project_id=? AND kind='render' AND status IN ('queued','running')", (pid,)).fetchone():
                raise ValueError("영상 제작 작업이 끝난 뒤 음악을 삭제하세요.")
            path = self.path(dict(row))
            relative = path.relative_to(self.storage.project_root(pid)).as_posix()
            if path.name != "music.wav" or not (relative.startswith("music/shared/") or relative.startswith("languages/")):
                raise ValueError("프로젝트 음악 파일 경로가 올바르지 않습니다.")
            if conn.execute("SELECT 1 FROM studio_assets WHERE relative_path=? AND id<>?", (row["relative_path"], asset_id)).fetchone():
                raise ValueError("다른 항목과 공유 중인 음악 파일은 삭제할 수 없습니다.")
            path.unlink(missing_ok=True)
            (path.parent / "generated.wav").unlink(missing_ok=True)
            conn.execute("DELETE FROM studio_assets WHERE id=?", (asset_id,))

    def image(self, pid, scene_id, raw, revision):
        record = self.document(pid)
        scene = next((s for s in record["document"]["scenes"] if s["scene_id"] == scene_id), None)
        if not scene:
            raise ValueError("장면이 없습니다.")
        target, filename = self.store_image(pid, raw)
        scene["image_path"] = filename
        self.save(record["document"], revision)
        return self.register(target, "image", pid, {"scene_id": scene_id})

    def upload_audio(self, raw, filename, pid=None, metadata=None, kind="reference"):
        suffix = Path(filename).suffix.lower()
        if suffix not in (".wav", ".mp3", ".webm", ".ogg", ".m4a"):
            raise ValueError("WAV, MP3 또는 브라우저 녹음 파일이 필요합니다.")
        folder = self.storage.project_root(pid) / "imports" if pid else contained(self.storage.data_root, "voices")
        folder.mkdir(parents=True, exist_ok=True)
        source = folder / f"{uuid4().hex}{suffix}"
        target = folder / f"{uuid4().hex}.wav"
        source.write_bytes(raw)
        try:
            length = media.normalize(source, target, max_seconds=301)
            if length > 300:
                target.unlink(missing_ok=True)
                raise ValueError("최대 5분 음성만 지원합니다.")
        finally:
            source.unlink(missing_ok=True)  # only the just-created temporary upload
        return self.register(target, kind, pid, {**(metadata or {}), "duration": length})

    def save_profile(self, payload, profile_id=None):
        if profile_id and any(p['profile_id'] == profile_id and p.get('provider') == 'fish-audio' for p in self.profiles()):
            raise ValueError("Fish 프로필은 Fish 설정에서 수정하세요.")
        kind = payload.get("kind", "clone")
        if kind == "clone":
            reference = self.asset(payload["reference_asset_id"])
            if reference["kind"] != "reference" or reference["project_id"] is not None:
                raise ValueError("음성 라이브러리 참조 파일이 필요합니다.")
        elif profile_id and not any(p["profile_id"] == profile_id for p in self.profiles()):
            raise ValueError("수정할 프로필이 없습니다.")
        profile_id = profile_id or uuid4().hex
        value = {**payload, "profile_id": profile_id, "revision": uuid4().hex}
        model_id = {"clone":"Qwen3-TTS-12Hz-0.6B-Base","preset":"Qwen3-TTS-12Hz-0.6B-CustomVoice","design":"Qwen3-TTS-12Hz-1.7B-VoiceDesign"}[kind]
        with self.db.connect() as conn:
            conn.execute("INSERT INTO voice_profiles VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(profile_id) DO UPDATE SET name=excluded.name,provider=excluded.provider,model_id=excluded.model_id,model_revision=excluded.model_revision,reference_asset_id=excluded.reference_asset_id,reference_text=excluded.reference_text,reference_language=excluded.reference_language,metadata_json=excluded.metadata_json", (profile_id, value["name"], "local-qwen", model_id, value["revision"], value.get("reference_asset_id"), value.get("reference_text", ""), value.get("reference_language", "ko-KR"), json.dumps(value, ensure_ascii=False)))
        return value

    def save_fish_profile(self, payload, profile_id=None):
        from .fish_audio import MODEL
        if profile_id and not any(p['profile_id'] == profile_id and p.get('provider') == 'fish-audio' for p in self.profiles()):
            raise ValueError("Fish 프로필을 찾을 수 없습니다.")
        existing = next((p for p in self.profiles() if p['profile_id'] == profile_id), None)
        if existing and all(existing.get(key) == value for key, value in payload.items()):
            return existing
        profile_id = profile_id or uuid4().hex
        value = {**payload, "profile_id": profile_id, "revision": uuid4().hex, "provider": "fish-audio", "kind": "fish"}
        with self.db.connect() as conn:
            conn.execute("INSERT INTO voice_profiles VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(profile_id) DO UPDATE SET name=excluded.name,model_revision=excluded.model_revision,metadata_json=excluded.metadata_json",
                         (profile_id, value['name'], 'fish-audio', MODEL, value['revision'], None, '', 'ko-KR', json.dumps(value, ensure_ascii=False)))
        return value

    def delete_profile(self, profile_id):
        with self.db.connect() as conn:
            documents = [json.loads(row[0]) for row in conn.execute("SELECT document_json FROM projects")]
        if any(b.get('fish_profile_id') == profile_id for doc in documents for lang in doc['localized_content'] for b in lang['voice_bindings']):
            raise ValueError("프로젝트에서 Fish 목소리 연결을 먼저 해제하세요.")
        with self.db.connect() as conn:
            if conn.execute("SELECT 1 FROM voice_bindings WHERE requested_profile_id=?", (profile_id,)).fetchone():
                raise ValueError("사용 중인 프로필입니다. 프로젝트 음성 연결을 먼저 해제하세요.")
            profile = next((p for p in self.profiles() if p["profile_id"] == profile_id), None)
            if not profile:
                raise ValueError("프로필이 없습니다.")
            conn.execute("DELETE FROM voice_profiles WHERE profile_id=?", (profile_id,))
        config = self.config()
        config["default_narrators"] = {k:v for k,v in config["default_narrators"].items() if v != profile_id}
        self.db.set_setting("engines", config)
        # Reference retained if another profile uses it; only explicit delete route invokes this.
        if profile.get("reference_asset_id") and not any(p.get("reference_asset_id") == profile["reference_asset_id"] for p in self.profiles()):
            asset = self.asset(profile["reference_asset_id"])
            self.path(asset).unlink(missing_ok=True)
            with self.db.connect() as conn:
                conn.execute("DELETE FROM studio_assets WHERE id=?", (asset["id"],))

    def voice_sample(self, pid, profile_id, revision, language_code, kind="production_preview"):
        return next((asset for asset in self.assets(pid)
            if asset["kind"] == kind
            and asset["metadata"].get("profile_id") == profile_id
            and asset["metadata"].get("profile_revision") == revision
            and asset["metadata"].get("language_code") == language_code
            and not asset["metadata"].get("trial")
            and self.path(asset).is_file()), None)

    def voice_reference(self, pid, profile, language_code):
        if profile.get('provider') == 'fish-audio':
            return None, None
        if profile.get("kind") == "clone":
            asset = self.asset(profile["reference_asset_id"])
            return asset, profile["reference_text"]
        asset = self.voice_sample(pid, profile["profile_id"], profile["revision"], language_code, "preview")
        return (asset, asset["metadata"]["text"]) if asset else (None, None)

    def line_signature(self, localized, line, pid=None):
        if localized.get('speech_provider') == 'fish-audio':
            binding = next(b for b in localized['voice_bindings'] if b['speaker_id'] == line['speaker_id'])
            profile = next((p for p in self.profiles() if p['profile_id'] == binding.get('fish_profile_id') and p.get('provider') == 'fish-audio'), None)
            return self.fish_signature(localized, line, profile)
        binding = next(b for b in localized["voice_bindings"] if b["speaker_id"] == line["speaker_id"])
        profile = next((p for p in self.profiles() if p["profile_id"] == binding["voice_profile_id"]), None)
        config = self.config()
        reference, _ = self.voice_reference(pid, profile, localized["language_code"]) if pid and profile else (None, None)
        return digest({"version": "base-source-ranked-1", "language": localized["language_code"], "text": line.get("spoken_text") or line["dialogue"], "speaker": line["speaker_id"], "speed": line["speed"], "profile": profile or binding["voice_profile_id"], "model": config["tts_model"], "reference": reference["sha256"] if reference else None})

    @staticmethod
    def fish_signature(localized, line, profile):
        from .fish_audio import MODEL, request_body
        return digest({'provider': 'fish-audio', 'model': MODEL, 'version': 1, 'language': localized['language_code'],
                       'profile': profile, 'body': request_body(profile, line) if profile else
                       {'text': line.get('spoken_text') or line['dialogue'], 'options': line.get('fish_options')}, 'line': line['dialogue_id']})

    def current_speech(self, pid, localized, line):
        signature = self.line_signature(localized, line, pid)
        return next((a for a in self.assets(pid) if a["kind"] == "speech" and a["metadata"].get("signature") == signature and a["metadata"].get("dialogue_id") == line["dialogue_id"] and not a["metadata"].get("trial") and self.path(a).is_file()), None)

    def speech_status(self, pid, language_code):
        document = self.document(pid)["document"]
        localized = next((item for item in document["localized_content"] if item["language_code"] == language_code), None)
        if not localized:
            raise ValueError("프로젝트에 없는 언어입니다.")
        lines = [line for scene in localized["scenes"] for line in scene["dialogues"]]
        ready = {}
        for line in lines:
            asset = self.current_speech(pid, localized, line)
            if asset:
                ready[line["dialogue_id"]] = asset["id"]
        return {"total": len(lines), "ready": len(ready), "assets": ready}

    def jobs(self, pid):
        with self.db.connect() as conn:
            rows = conn.execute("SELECT jobs.*, studio_requests.result_json, studio_requests.payload_json FROM jobs JOIN studio_requests USING(job_id) WHERE project_id=? ORDER BY created_at DESC LIMIT 100", (pid,)).fetchall()
        return [{**dict(row), "result": json.loads(row["result_json"]) if row["result_json"] else None,
                 "provider": json.loads(row["payload_json"]).get("provider", "local-qwen"),
                 "preview": bool(json.loads(row["payload_json"]).get("preview_text")),
                 "name": json.loads(row["payload_json"]).get("music_name") or
                 (f"JSON 음악 {len(json.loads(row['payload_json']).get('items', []))}곡" if row["kind"] == "music_batch" else None)} for row in rows]

    def delete_failed_job(self, pid, job_id):
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT kind, status, language_code FROM jobs WHERE project_id=? AND job_id=?", (pid, job_id)).fetchone()
            if not row or row["status"] not in ("failed", "cancelled"):
                raise ValueError("실패하거나 취소된 작업만 삭제할 수 있습니다.")
            if row["kind"] in ("music", "music_batch"):
                root = self.storage.project_root(pid)
                parent = contained(root, f"languages/{row['language_code']}/music" if row["language_code"] else "music/shared")
                folders = [parent / job_id] if row["kind"] == "music" else [parent / f"{job_id}-{index}" for index in range(100)]
                for folder in folders:
                    if not folder.is_dir():
                        continue
                    for filename in ("generated.wav", "music.wav"):
                        file = folder / filename
                        relative = str(file.resolve().relative_to(self.storage.data_root.resolve()))
                        if file.is_file() and not conn.execute("SELECT 1 FROM studio_assets WHERE relative_path=?", (relative,)).fetchone():
                            file.unlink()
                    if not any(folder.iterdir()):
                        folder.rmdir()
            conn.execute("DELETE FROM studio_requests WHERE job_id=?", (job_id,))
            conn.execute("DELETE FROM jobs WHERE job_id=?", (job_id,))
        self.events.pop(job_id, None)
        return {"deleted": True}

    def enqueue(self, pid, payload):
        record = self.document(pid)
        payload = {**payload, "expected_revision": record["revision"]}
        job_id = uuid4().hex
        with self.db.connect() as conn:
            conn.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?)", (job_id, pid, payload.get("language_code"), payload["kind"], "queued", 0, None, now(), now()))
            conn.execute("INSERT INTO studio_requests VALUES(?,?,NULL,?)", (job_id, json.dumps(payload), record["revision"]))
        event = threading.Event()
        self.events[job_id] = event
        self.executor.submit(self.execute, job_id, pid, payload, event)
        return {"job_id": job_id}

    def state(self, job_id, status, progress=0, error=None):
        with self.db.connect() as conn:
            conn.execute("UPDATE jobs SET status=?,progress=?,error=?,updated_at=? WHERE job_id=?", (status, progress, error, now(), job_id))

    def cancel(self, job_id):
        if job_id in self.events:
            self.events[job_id].set()

    def retry(self, job_id):
        with self.db.connect() as conn:
            row = conn.execute("SELECT project_id,status,payload_json FROM jobs JOIN studio_requests USING(job_id) WHERE job_id=?", (job_id,)).fetchone()
        if not row or row["status"] not in ("failed", "cancelled"):
            raise ValueError("실패·취소된 작업만 재시도할 수 있습니다.")
        payload = json.loads(row["payload_json"])
        if payload.get("provider") not in ("local-qwen", "local-ace", "fish-audio"):
            raise ValueError("이전 버전의 지원하지 않는 작업은 재시도할 수 없습니다.")
        return self.enqueue(row["project_id"], payload)

    def execute(self, job_id, pid, payload, cancel):
        try:
            if cancel.is_set():
                raise media.Cancelled()
            self.state(job_id, "running")
            current = self.document(pid)
            if current["revision"] != payload["expected_revision"]:
                raise ValueError("작업 대기 중 원고가 바뀌었습니다. 최신 내용으로 다시 요청하세요.")
            doc = current["document"]
            if payload["kind"] == "render":
                from .render import render
                result = render(self, doc, payload, job_id, cancel)
            elif payload["kind"] == "music_batch":
                results = []
                for index, item in enumerate(payload["items"]):
                    if cancel.is_set():
                        raise media.Cancelled()
                    result = self.music(doc, {**payload, **item, "kind": "music"}, f"{job_id}-{index}", cancel)
                    results.extend(result["assets"])
                    self.state(job_id, "running", (index + 1) / len(payload["items"]))
                result = {"assets": results}
            elif payload["kind"] == "music":
                result = self.music(doc, payload, job_id, cancel)
            else:
                result = self.speech(doc, payload, job_id, cancel)
            if cancel.is_set():
                raise media.Cancelled()
            if self.document(pid)["revision"] != payload["expected_revision"]:
                raise ValueError("작업 중 원고가 바뀌었습니다. 생성 결과를 사용하지 않고 최신 내용으로 다시 요청하세요.")
            with self.db.connect() as conn:
                conn.execute("UPDATE studio_requests SET result_json=? WHERE job_id=?", (json.dumps(result), job_id))
            self.state(job_id, "completed", 1)
        except media.Cancelled:
            self.state(job_id, "cancelled", error="사용자가 취소했습니다.")
        except Exception as error:
            if payload.get('provider') == 'fish-audio' and '인증에 실패' in str(error):
                self.fish_auth = 'error'
            self.state(job_id, "failed", error=str(error)[-3000:])
        finally:
            self.events.pop(job_id, None)

    def worker(self, payload, folder, executable, cancel):
        request_file = folder / f"worker-{uuid4().hex}.json"
        atomic_json(request_file, payload)
        try:
            media.run([executable, Path(__file__).with_name("ai_worker.py"), request_file], cancel, env={**os.environ, "PYTHONUTF8": "1"}, timeout=7200)
        finally:
            request_file.unlink(missing_ok=True)

    def speech(self, doc, payload, job_id, cancel):
        if payload.get('provider') == 'fish-audio':
            return self.fish_speech(doc, payload, job_id, cancel)
        pid = doc["project_id"]
        config = self.config()
        lang = payload["language_code"]
        localized = next(item for item in doc["localized_content"] if item["language_code"] == lang)
        if not payload.get('preview_text') and localized.get('speech_provider', 'local-qwen') != 'local-qwen':
            raise ValueError("저장된 음성 엔진이 변경되었습니다. 다시 생성 요청하세요.")
        folder = contained(self.storage.project_root(pid), f"languages/{lang}/audio/{job_id}")
        folder.mkdir(parents=True)
        if payload.get("preview_text"):
            return self.production_preview(pid, lang, payload, job_id, cancel, folder, config)
        lines = [(s["scene_id"], line) for s in localized["scenes"] for line in s["dialogues"] if (not payload.get("scene_id") or s["scene_id"] == payload["scene_id"]) and (not payload.get("dialogue_id") or line["dialogue_id"] == payload["dialogue_id"])]
        if not lines:
            raise ValueError("생성할 대사가 없습니다.")
        profiles = {profile["profile_id"]: profile for profile in self.profiles()}
        bindings = {binding["speaker_id"]: binding["voice_profile_id"] for binding in localized["voice_bindings"]}
        missing = []
        for _, line in lines:
            profile = profiles.get(bindings.get(line["speaker_id"]))
            if not profile or not self.voice_reference(pid, profile, lang)[0]:
                name = profile["name"] if profile else line["speaker_id"]
                if name not in missing:
                    missing.append(name)
        if missing:
            raise ValueError("음성 관리에서 목소리 원본 샘플을 먼저 준비하세요: " + ", ".join(missing))
        results = []
        for index, (scene_id, line) in enumerate(lines):
            if cancel.is_set():
                raise media.Cancelled()
            if not payload.get("force"):
                cached = self.current_speech(pid, localized, line)
                if cached:
                    results.append(cached["id"])
                    continue
            raw = folder / f"raw-{index}.wav"
            target = folder / f"line-{index}.wav"
            profile_id = None
            profile_revision = None
            profile_id = next(b["voice_profile_id"] for b in localized["voice_bindings"] if b["speaker_id"] == line["speaker_id"])
            profile = next((p for p in self.profiles() if p["profile_id"] == profile_id), None)
            if not profile:
                raise ValueError(f"{line['speaker_id']}: 음성 프로필을 지정하세요.")
            profile_revision = profile["revision"]
            signature = self.line_signature(localized, line, pid)
            reference, transcript = self.voice_reference(pid, profile, lang)
            if not reference:
                raise ValueError(f"{profile['name']}: {lang} 원본 목소리 샘플이 없습니다. 음성 관리에서 먼저 준비하세요.")
            model_path = config["tts_model"]
            score_file = folder / f"score-{index}.json"
            worker_payload = {"kind": "speech", "mode": "clone", "output": str(raw), "model_path": model_path, "device": config["device"], "text": line.get("spoken_text") or line["dialogue"], "language": {"ko-KR":"Korean", "en-US":"English", "es-ES":"Spanish"}.get(lang, lang), "reference": str(self.path(reference)), "transcript": transcript, "seed": int(digest({"profile": profile_id, "reference": reference["sha256"]})[:8], 16), "min_speaker_similarity": .72, "max_attempts": 2, "score_output": str(score_file)}
            self.worker(worker_payload, folder, config["speech_python"], cancel)
            score = json.loads(score_file.read_text(encoding="utf-8"))
            length = media.normalize(raw, target, cancel, speed=line["speed"])
            result = self.register(target, "speech", pid, {"language_code": lang, "scene_id": scene_id, "dialogue_id": line["dialogue_id"], "profile_id": profile_id, "profile_revision": profile_revision, "signature": signature, "duration": length, "trial": False, "provider": "local-qwen", "model": model_path, "text": line["dialogue"], "voice_reference_id": reference["id"], "speaker_similarity": score["speaker_similarity"], "attempts": score["attempts"]})
            results.append(result["id"])
            self.state(job_id, "running", (index + 1) / len(lines))
        return {"assets": results}

    def fish_speech(self, doc, payload, job_id, cancel):
        from .fish_audio import MODEL, request_body, generate
        pid, lang = doc['project_id'], payload['language_code']
        localized = next(item for item in doc['localized_content'] if item['language_code'] == lang)
        profiles = {p['profile_id']: p for p in self.profiles() if p.get('provider') == 'fish-audio'}
        preview = bool(payload.get('preview_text'))
        if not preview and localized.get('speech_provider') != 'fish-audio':
            raise ValueError("Fish Audio 엔진 선택을 먼저 저장하세요.")
        bindings = {b['speaker_id']: b.get('fish_profile_id') for b in localized['voice_bindings']}
        lines = [(s['scene_id'], line, bindings.get(line['speaker_id'])) for s in localized['scenes'] for line in s['dialogues']
                 if (not payload.get('scene_id') or s['scene_id'] == payload['scene_id']) and (not payload.get('dialogue_id') or line['dialogue_id'] == payload['dialogue_id'])]
        if preview:
            lines = [(None, {'dialogue': payload['preview_text']}, payload.get('profile_id'))]
        if not lines or any(profile_id not in profiles for _, _, profile_id in lines):
            raise ValueError("생성할 대사와 캐릭터별 Fish 목소리 연결을 확인하세요.")
        folder = contained(self.storage.project_root(pid), f'languages/{lang}/audio/{job_id}')
        folder.mkdir(parents=True)
        results = []
        for index, (scene_id, line, profile_id) in enumerate(lines):
            if cancel.is_set():
                raise media.Cancelled()
            if not preview and not payload.get('force'):
                cached = self.current_speech(pid, localized, line)
                if cached:
                    results.append(cached['id'])
                    continue
            profile = profiles[profile_id]
            body = request_body(profile, line)
            raw = folder / f"source-{index}.{body['format']}"
            target = folder / f'line-{index}.wav'
            source = raw
            try:
                generate(body, raw, cancel)
                if body['format'] == 'pcm':
                    import wave
                    source = folder / f'source-{index}.wav'
                    with wave.open(str(source), 'wb') as wrapped:
                        wrapped.setparams((1, 2, body['sample_rate'], 0, 'NONE', 'not compressed'))
                        wrapped.writeframes(raw.read_bytes())
                # Reject overlong results instead of silently truncating at the normalizer's 300s default.
                length = media.normalize(source, target, cancel, max_seconds=301)
                if length >= 300:
                    raise ValueError("대사 음성이 5분 이상입니다. 대사를 나누어 생성하세요.")
                if cancel.is_set():
                    raise media.Cancelled()
                metadata = {'provider': 'fish-audio', 'model': MODEL, 'language_code': lang, 'scene_id': scene_id,
                            'profile_id': profile_id, 'profile_revision': profile['revision'], 'duration': length,
                            'trial': False, 'text': line['dialogue'], 'request': body}
                if not preview:
                    metadata.update(dialogue_id=line['dialogue_id'], signature=self.fish_signature(localized, line, profile))
                asset = self.register(target, 'production_preview' if preview else 'speech', pid, metadata)
                results.append(asset['id'])
            except Exception:
                raw.unlink(missing_ok=True)
                if body['format'] == 'pcm':
                    source.unlink(missing_ok=True)
                target.unlink(missing_ok=True)
                raise
            self.state(job_id, 'running', (index + 1) / len(lines))
        return {'assets': results}

    def production_preview(self, pid, lang, payload, job_id, cancel, folder, config):
        profile_id = payload.get("profile_id")
        profile = next((p for p in self.profiles() if p["profile_id"] == profile_id), None)
        if not profile:
            raise ValueError("미리듣기를 만들 목소리 프로필을 선택하세요.")
        language = {"ko-KR":"Korean", "en-US":"English", "es-ES":"Spanish"}.get(lang, lang)
        source = self.voice_sample(pid, profile_id, profile["revision"], lang, "preview")
        if profile["kind"] == "clone":
            reference = self.asset(profile["reference_asset_id"])
            source_path, source_text, source_sha = self.path(reference), profile["reference_text"], reference["sha256"]
        else:
            if not source:
                raw_source, normalized_source = folder / "source-raw.wav", folder / "source.wav"
                mode = profile["kind"]
                model_path = config["tts_custom_model"] if mode == "preset" else config["tts_design_model"]
                request = {"kind": "speech", "mode": mode, "output": str(raw_source), "model_path": model_path, "text": payload["preview_text"], "language": language}
                request["speaker" if mode == "preset" else "instruct"] = profile["preset_speaker"] if mode == "preset" else profile["voice_description"]
                self.worker(request, folder, config["speech_python"], cancel)
                length = media.normalize(raw_source, normalized_source, cancel)
                source = self.register(normalized_source, "preview", pid, {"language_code": lang, "profile_id": profile_id, "profile_revision": profile["revision"], "text": payload["preview_text"], "duration": length, "trial": False, "model": model_path})
                self.state(job_id, "running", .5)
            source_path, source_text, source_sha = self.path(source), source["metadata"]["text"], source["sha256"]
        raw, target = folder / "production-raw.wav", folder / "production.wav"
        self.worker({"kind": "speech", "mode": "clone", "output": str(raw), "model_path": config["tts_model"], "text": payload["preview_text"], "language": language, "reference": str(source_path), "transcript": source_text, "seed": int(digest({"profile": profile_id, "source": source_sha})[:8], 16)}, folder, config["speech_python"], cancel)
        length = media.normalize(raw, target, cancel)
        result = self.register(target, "production_preview", pid, {"language_code": lang, "profile_id": profile_id, "profile_revision": profile["revision"], "text": payload["preview_text"], "source_sha256": source_sha, "duration": length, "trial": False, "model": config["tts_model"]})
        self.state(job_id, "running", 1)
        return {"assets": [result["id"]]}

    def music(self, doc, payload, job_id, cancel):
        config = self.config()
        pid = doc["project_id"]
        lang, scene_id = payload.get("language_code"), payload.get("scene_id")
        spec = doc["music"]
        if scene_id:
            scene = next(s for s in doc["scenes"] if s["scene_id"] == scene_id)
            spec = scene.get("music") or spec
        if lang:
            localized = next(l for l in doc["localized_content"] if l["language_code"] == lang)
            spec = localized.get("music_override") or spec
        prompt = payload.get("prompt") or ", ".join([spec["music_prompt"], *spec["mood_tags"]])
        if not prompt.strip():
            raise ValueError("음악 프롬프트를 입력하세요.")
        folder = contained(self.storage.project_root(pid), f"languages/{lang}/music/{job_id}" if lang else f"music/shared/{job_id}")
        folder.mkdir(parents=True)
        raw, target = folder / "generated.wav", folder / "music.wav"
        signature = digest({"spec": spec, "prompt": prompt, "seconds": payload["seconds"], "seed": payload["seed"], "model": config["music_model"]})
        self.worker({"kind":"music", "output":str(raw), "model_path":config["music_model"], "device":config["device"], "prompt":prompt, "seconds":payload["seconds"], "seed":payload["seed"]}, folder, config["music_python"], cancel)
        length = media.normalize(raw, target, cancel)
        result = self.register(target, "music", pid, {"name":payload.get("music_name") or prompt[:100], "language_code":lang, "scene_id":scene_id, "scope":"video" if payload.get("whole_video") else "scene" if scene_id else "shared", "prompt":prompt, "music_prompt":spec["music_prompt"], "seed":payload["seed"], "signature":signature, "duration":length, "model":config["music_model"], "provider":"local-ace", "spec_hash":digest(spec)})
        return {"assets":[result["id"]]}
