import json
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .database import Conflict, Database
from .models import AddLanguage, CreateProject, ProjectDocument, SaveProject, StorageSettings
from .providers import PROVIDER_CATALOG
from .storage import Storage, contained
from .studio import Studio
from .studio_api import router as studio_router

MAX_BODY = 4 * 1024 * 1024
ALLOWED_ORIGINS = {f"http://{host}:{port}" for host in ("localhost", "127.0.0.1") for port in (8000, 5173)}


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.storage = Storage()
    app.state.db = Database(contained(app.state.storage.data_root, "database/fairytale.sqlite3"))
    app.state.token = secrets.token_urlsafe(32)
    app.state.studio = Studio(app.state.storage, app.state.db)
    yield
    app.state.studio.close()


app = FastAPI(title="FairyTale Local API", version="0.1.0", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


@app.middleware("http")
async def local_access(request: Request, call_next):
    if request.url.path.startswith("/api/"):
        if request.headers.get("sec-fetch-site") == "cross-site":
            return JSONResponse({"detail": "외부 사이트에서 접근할 수 없습니다."}, status_code=403)
        origin = request.headers.get("origin")
        if origin and origin not in ALLOWED_ORIGINS:
            return JSONResponse({"detail": "허용되지 않은 Origin입니다."}, status_code=403)
        if request.headers.get("x-fairytale-client") != "local-web":
            return JSONResponse({"detail": "로컬 앱 헤더가 필요합니다."}, status_code=403)
        if request.url.path != "/api/session":
            supplied = request.headers.get("x-fairytale-token", "")
            if not secrets.compare_digest(supplied.encode("utf-8"), request.app.state.token.encode("utf-8")):
                return JSONResponse({"detail": "앱 연결이 만료되었습니다. 새로고침하세요."}, status_code=401)
        if request.method in {"POST", "PUT", "PATCH"}:
            content_type = request.headers.get("content-type", "").split(";")[0]
            if content_type not in ("application/json", "multipart/form-data"):
                return JSONResponse({"detail": "JSON 요청만 지원합니다."}, status_code=415)
            size = 0
            chunks = []
            async for chunk in request.stream():
                size += len(chunk)
                if size > (32*1024*1024 if content_type == "multipart/form-data" else MAX_BODY):
                    return JSONResponse({"detail": "요청 크기 제한을 초과했습니다."}, status_code=413)
                chunks.append(chunk)
            request._body = b"".join(chunks)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    return response


@app.exception_handler(Conflict)
async def conflict_handler(request: Request, error: Conflict):
    return JSONResponse({"detail": str(error)}, status_code=409)


@app.exception_handler(ValueError)
async def value_error_handler(request: Request, error: ValueError):
    return JSONResponse({"detail": str(error)}, status_code=422)


@app.exception_handler(RequestValidationError)
async def request_validation_handler(request: Request, error: RequestValidationError):
    return JSONResponse({"detail": [{"loc": list(item["loc"]), "msg": item["msg"]} for item in error.errors()]}, status_code=422)


@app.exception_handler(OSError)
async def storage_error_handler(request: Request, error: OSError):
    return JSONResponse({"detail": "저장소에 접근하지 못했습니다. 경로·권한·디스크 공간을 확인하세요."}, status_code=503)


def get_project(request: Request, project_id: str):
    result = request.app.state.db.get(project_id)
    if result is None:
        raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
    return result


def enrich(request: Request, result: dict):
    storage = request.app.state.storage
    doc = result["document"]
    root = storage.project_root(doc["project_id"])
    warnings = []
    for scene in doc["scenes"]:
        try:
            exists = contained(root, scene["image_path"]).is_file()
        except ValueError:
            exists = False
        if not exists:
            warnings.append(f"{scene['scene_id']}: 이미지가 없습니다 ({scene['image_path']}).")
    for localized in doc["localized_content"]:
        if any(not scene["dialogues"] for scene in localized["scenes"]):
            warnings.append(f"{localized['language_code']}: 원고가 비어 있는 장면이 있습니다.")
        for binding in localized["voice_bindings"]:
            profile_id = binding.get('fish_profile_id') if localized.get('speech_provider') == 'fish-audio' else binding['voice_profile_id']
            if profile_id is None:
                warnings.append(f"{localized['language_code']} / {binding['speaker_id']}: 음성 미지정")
            elif not any(p['profile_id'] == profile_id for p in request.app.state.studio.profiles()):
                warnings.append(f"{localized['language_code']} / {binding['speaker_id']}: 음성 프로필을 찾을 수 없습니다.")
    return {**result, "project_path": str(root), "warnings": warnings}


def persist(request: Request, document: ProjectDocument, revision: int | None = None):
    result = request.app.state.db.save(document, revision)
    enriched = enrich(request, result)
    try:
        request.app.state.storage.materialize(result["document"])
    except (OSError, ValueError):
        enriched["warnings"].append("DB 저장은 완료했으나 project.json 또는 폴더 갱신에 실패했습니다. 저장 경로를 확인한 뒤 다시 저장하세요.")
    return enriched


@app.get("/api/session")
def session(request: Request):
    return {"token": request.app.state.token}


@app.get("/api/health")
def health():
    return {"status": "ok", "phase": 6, "inference_enabled": True, "models_verified": False}


@app.get("/api/schema")
def schema():
    return ProjectDocument.model_json_schema()


@app.get("/api/providers")
def providers():
    return PROVIDER_CATALOG


@app.get("/api/settings")
def settings(request: Request):
    storage = request.app.state.storage
    pending = None
    if storage.config_path.exists():
        pending = json.loads(storage.config_path.read_text(encoding="utf-8"))
    return {"active": {"data_root": str(storage.data_root), "model_root": str(storage.model_root)}, "next_start": pending}


@app.put("/api/settings")
def update_settings(payload: StorageSettings, request: Request):
    try:
        return request.app.state.storage.save_next_start(payload)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@app.get("/api/projects")
def projects(request: Request):
    return request.app.state.db.list()


@app.post("/api/projects", status_code=201)
def create_project(payload: CreateProject, request: Request):
    document = ProjectDocument.model_validate({
        "project_id": f"story-{uuid4().hex}",
        "source_language": payload.source_language,
        "characters": [{"character_id": "narrator", "name": "내레이터", "role": "narrator"}],
        "localized_content": [{"language_code": payload.source_language, "title": payload.title, "voice_bindings": [{"speaker_id": "narrator", "voice_profile_id": None}]}],
    })
    return persist(request, document)


@app.post("/api/projects/import", status_code=201)
def import_project(document: ProjectDocument, request: Request):
    return persist(request, document)


@app.get("/api/projects/{project_id}")
def project(project_id: str, request: Request):
    return enrich(request, get_project(request, project_id))


@app.put("/api/projects/{project_id}")
def update_project(project_id: str, payload: SaveProject, request: Request):
    if project_id != payload.document.project_id:
        raise HTTPException(422, "프로젝트 ID를 변경할 수 없습니다.")
    get_project(request, project_id)
    return persist(request, payload.document, payload.revision)


@app.post("/api/projects/{project_id}/languages", status_code=201)
def add_language(project_id: str, payload: AddLanguage, request: Request):
    result = get_project(request, project_id)
    doc = result["document"]
    if payload.language_code in [item["language_code"] for item in doc["localized_content"]]:
        raise Conflict("이미 존재하는 언어입니다.")
    doc["target_languages"].append(payload.language_code)
    doc["localized_content"].append({"language_code": payload.language_code, "title": payload.title,
        "voice_bindings": [{"speaker_id": item["character_id"], "voice_profile_id": None} for item in doc["characters"]],
        "scenes": [{"scene_id": item["scene_id"], "dialogues": []} for item in doc["scenes"]]})
    try:
        validated = ProjectDocument.model_validate(doc)
    except ValidationError as error:
        raise HTTPException(422, "언어 수 제한 또는 데이터 구조를 확인하세요.") from error
    return persist(request, validated, payload.revision)


app.include_router(studio_router)

# A production build is served by the same loopback server; Vite proxies /api in development.
dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if dist.is_dir():
    app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
