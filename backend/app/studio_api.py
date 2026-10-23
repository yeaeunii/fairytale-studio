import shutil
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import Field, SecretStr, model_validator

from . import media
from .models import StrictModel, Identifier, Language, FishOptions

router = APIRouter(prefix="/api")


def studio(request):
    return request.app.state.studio


class Profile(StrictModel):
    name: str = Field(min_length=1,max_length=100)
    kind: Literal["clone","preset","design"] = "clone"
    reference_asset_id: Identifier | None = None
    reference_text: str = Field(default="",max_length=5000)
    reference_language: Language = "ko-KR"
    preset_speaker: Literal["Vivian","Serena","Uncle_Fu","Dylan","Eric","Ryan","Aiden","Ono_Anna","Sohee"] | None = None
    voice_description: str = Field(default="",max_length=500)

    @model_validator(mode="after")
    def required_voice_source(self):
        if self.kind == "clone" and (not self.reference_asset_id or not self.reference_text.strip()):
            raise ValueError("복제 목소리는 참조 음성과 녹음 내용이 필요합니다.")
        if self.kind == "preset" and not self.preset_speaker:
            raise ValueError("기본 목소리를 선택하세요.")
        if self.kind == "design" and not self.voice_description.strip():
            raise ValueError("목소리 설명을 입력하세요.")
        return self


class Engines(StrictModel):
    speech_python: str = Field(max_length=500)
    music_python: str = Field(max_length=500)
    tts_model: str = Field(max_length=500)
    tts_custom_model: str = Field(default="",max_length=500)
    tts_design_model: str = Field(default="",max_length=500)
    music_model: str = Field(max_length=500)
    device: Literal["cpu"] = "cpu"
    music_provider: Literal["local-ace"] = "local-ace"
    default_narrators: dict[str,str] = Field(default_factory=dict)


class MusicBatchItem(StrictModel):
    music_name: str = Field(min_length=1, max_length=100)
    prompt: str = Field(min_length=1, max_length=2000)
    seconds: float = Field(ge=10, le=120)
    seed: int = Field(default=1042,ge=0,le=2147483647)
    scene_id: Identifier | None = None
    whole_video: bool = False


class JobRequest(StrictModel):
    kind: Literal["speech","music","music_batch","render"]
    video_format: Literal["landscape", "shorts"] = "landscape"
    music_name: str | None = Field(default=None,max_length=100)
    language_code: Language | None = None
    scene_id: Identifier | None = None
    dialogue_id: Identifier | None = None
    provider: Literal["local-qwen","local-ace","fish-audio"] = "local-qwen"
    force: bool = False
    profile_id: Identifier | None = None
    preview_text: str | None = Field(default=None,max_length=1000)
    prompt: str | None = Field(default=None,max_length=2000)
    seconds: float = Field(default=30,ge=10,le=120)
    seed: int = Field(default=1042,ge=0,le=2147483647)
    include_music: bool = True
    music_gain_db: float = Field(default=-18,ge=-40,le=0)
    items: list[MusicBatchItem] = Field(default_factory=list, max_length=100)


class Export(StrictModel):
    directory: str = Field(min_length=1,max_length=500)


class FishKey(StrictModel):
    key: SecretStr = Field(min_length=10, max_length=1000)


class FishProfile(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    reference_id: str = Field(default="", pattern=r"^(?:[a-zA-Z0-9_-]{1,128})?$")
    fish_options: FishOptions = Field(default_factory=FishOptions)


@router.get("/fish/key")
def fish_key_status(request: Request):
    from .credentials import read_key
    return {"registered": bool(read_key()), "authentication": studio(request).fish_auth}


@router.put("/fish/key")
def fish_key_save(payload: FishKey, request: Request):
    from .credentials import save_key
    key = payload.key.get_secret_value().strip()
    if not key or any(c.isspace() for c in key):
        raise ValueError("API Key에 공백이 포함되어 있습니다.")
    save_key(key)
    studio(request).fish_auth = "unverified"
    return {"saved": True}


@router.delete("/fish/key")
def fish_key_delete(request: Request):
    from .credentials import delete_key
    delete_key()
    studio(request).fish_auth = "unverified"
    return {"deleted": True}


@router.get("/fish/models")
def fish_models(request: Request, title: str = "", language: str = "", own: bool = False, page: int = 1):
    from .fish_audio import models
    if len(title) > 100 or len(language) > 35 or page < 1 or page > 1000:
        raise ValueError("검색 조건을 확인하세요.")
    try:
        result = models(title, language, own, page)
        studio(request).fish_auth = "verified"
        return result
    except ValueError as error:
        studio(request).fish_auth = "error" if "인증" in str(error) else "unverified"
        raise


@router.post("/fish/voices")
def fish_profile_create(payload: FishProfile, request: Request):
    return studio(request).save_fish_profile(payload.model_dump())


@router.put("/fish/voices/{profile_id}")
def fish_profile_edit(profile_id: str, payload: FishProfile, request: Request):
    return studio(request).save_fish_profile(payload.model_dump(), profile_id)


async def read_upload(file, limit):
    chunks, size = [],0
    while chunk := await file.read(1024*1024):
        size += len(chunk)
        if size > limit:
            raise HTTPException(413,"파일 크기 제한을 초과했습니다.")
        chunks.append(chunk)
    return b"".join(chunks)


@router.get("/studio/status")
def status(request:Request):
    value = studio(request)
    config = value.config()
    return {"engines":config,"hardware":media.hardware(),"tts_files_present":(Path(config["tts_model"])/"config.json").is_file(),"custom_files_present":(Path(config["tts_custom_model"])/"config.json").is_file(),"design_files_present":(Path(config["tts_design_model"])/"config.json").is_file(),"music_files_present":value.music_ready(config)}


@router.put("/studio/engines")
def engines(payload:Engines,request:Request):
    for key in ("speech_python","music_python"):
        path=Path(getattr(payload,key))
        if not path.is_absolute() or path.name.lower() not in ("python.exe","python","python3") or not path.is_file():
            raise ValueError("설치된 Python 실행 파일의 절대 경로를 입력하세요.")
    for key in ("tts_model","tts_custom_model","tts_design_model","music_model"):
        studio(request).storage.checked_root(getattr(payload,key))
    studio(request).db.set_setting("engines",payload.model_dump())
    return {"saved":True}


@router.post("/projects/{pid}/images/{scene_id}")
async def image(pid:str,scene_id:str,request:Request,file:UploadFile=File(),revision:int=Form()):
    return studio(request).image(pid,scene_id,await read_upload(file,20*1024*1024),revision)


@router.post("/projects/{pid}/image-library")
async def image_library(pid:str,request:Request,file:UploadFile=File()):
    return studio(request).image_library(pid,await read_upload(file,20*1024*1024),file.filename or "")


@router.delete("/projects/{pid}/image-library/{asset_id}")
def delete_image_library(pid:str,asset_id:str,request:Request):
    studio(request).delete_library_image(pid,asset_id)
    return {"deleted":True}


@router.get("/projects/{pid}/assets")
def assets(pid:str,request:Request):
    return studio(request).assets(pid)


@router.delete("/projects/{pid}/music/{asset_id}")
def delete_music(pid:str,asset_id:str,request:Request):
    studio(request).delete_music(pid,asset_id)
    return {"deleted":True}


@router.get("/assets/{asset_id}/file")
def asset_file(asset_id:str,request:Request):
    value=studio(request)
    asset=value.asset(asset_id)
    path=value.path(asset)
    if not path.is_file():
        raise HTTPException(404,"파일이 없습니다.")
    return FileResponse(path)


@router.post("/assets/{asset_id}/export")
def export(asset_id:str,payload:Export,request:Request):
    value=studio(request)
    asset=value.asset(asset_id)
    if asset["kind"] != "video" or asset["metadata"].get("trial"):
        raise ValueError("제작 완료된 로컬 영상만 내보낼 수 있습니다.")
    folder=value.storage.checked_root(payload.directory)
    if not folder.is_dir():
        raise ValueError("기존 대상 폴더를 입력하세요.")
    source=value.path(asset)
    target=folder/source.name
    # Exclusive creation: never overwrite existing user files.
    created = False
    try:
        with target.open("xb") as out,source.open("rb") as incoming:
            created = True
            shutil.copyfileobj(incoming,out)
    except Exception:
        # A failed copy must not leave a partial user-facing MP4.
        if created:
            target.unlink(missing_ok=True)
        raise
    return {"path":str(target)}


@router.get("/voices")
def voices(request:Request):
    return studio(request).profiles()


@router.post("/voices/reference")
async def reference(request:Request,file:UploadFile=File()):
    return studio(request).upload_audio(await read_upload(file,30*1024*1024),file.filename or "recording.webm")


@router.post("/voices")
def create_voice(payload:Profile,request:Request):
    return studio(request).save_profile(payload.model_dump())


@router.put("/voices/{profile_id}")
def edit_voice(profile_id:str,payload:Profile,request:Request):
    return studio(request).save_profile(payload.model_dump(),profile_id)


@router.delete("/voices/{profile_id}")
def delete_voice(profile_id:str,request:Request,confirm:bool=False):
    if not confirm:
        raise ValueError("프로필과 참조 파일 삭제 확인이 필요합니다.")
    studio(request).delete_profile(profile_id)
    return {"deleted":True}


@router.post("/projects/{pid}/speech-upload")
async def speech_upload(pid:str,request:Request,file:UploadFile=File(),language_code:str=Form(),dialogue_id:str=Form()):
    value=studio(request)
    doc=value.document(pid)["document"]
    localized=next((l for l in doc["localized_content"] if l["language_code"]==language_code),None)
    if not localized:
        raise ValueError("언어가 없습니다.")
    for scene in localized["scenes"]:
        for line in scene["dialogues"]:
            if line["dialogue_id"]==dialogue_id:
                return value.upload_audio(await read_upload(file,30*1024*1024),file.filename or "audio.wav",pid,{"language_code":language_code,"scene_id":scene["scene_id"],"dialogue_id":dialogue_id,"signature":value.line_signature(localized,line,pid),"provider":"user-recording","trial":False},"speech")
    raise ValueError("대사가 없습니다.")


@router.get("/projects/{pid}/jobs")
def jobs(pid:str,request:Request):
    return studio(request).jobs(pid)


@router.get("/projects/{pid}/speech-status/{language_code}")
def speech_status(pid:str,language_code:Language,request:Request):
    return studio(request).speech_status(pid,language_code)


@router.post("/projects/{pid}/jobs",status_code=202)
def enqueue(pid:str,payload:JobRequest,request:Request):
    value=studio(request)
    doc=value.document(pid)["document"]
    if payload.kind not in ("music", "music_batch") and payload.language_code is None:
        raise ValueError("언어를 선택하세요.")
    if payload.language_code and payload.language_code not in [l["language_code"] for l in doc["localized_content"]]:
        raise ValueError("프로젝트에 없는 언어입니다.")
    if payload.scene_id and payload.scene_id not in [s["scene_id"] for s in doc["scenes"]]:
        raise ValueError("프로젝트에 없는 장면입니다.")
    if payload.kind in ("music", "music_batch") and not value.music_ready():
        raise ValueError("ACE-Step 모델 파일 또는 전용 Python 환경이 없습니다. 설치 상태를 확인하세요.")
    if payload.kind == "speech":
        localized = next(l for l in doc['localized_content'] if l['language_code'] == payload.language_code)
        expected = localized.get('speech_provider', 'local-qwen')
        if payload.preview_text:
            profile = next((p for p in value.profiles() if p['profile_id'] == payload.profile_id), None)
            if not profile:
                raise ValueError("목소리 프로필을 선택하세요.")
            expected = profile.get('provider', 'local-qwen')
        if payload.provider != expected:
            raise ValueError("저장된 음성 엔진과 요청이 다릅니다. 설정을 저장하고 다시 요청하세요.")
    if payload.kind == "music_batch":
        if not payload.items:
            raise ValueError("음악 JSON에 항목이 없습니다.")
        scene_ids = [item.scene_id for item in payload.items if item.scene_id]
        valid_ids = {scene["scene_id"] for scene in doc["scenes"]}
        if any(scene_id not in valid_ids for scene_id in scene_ids) or len(scene_ids) != len(set(scene_ids)):
            raise ValueError("장면 연결이 올바르지 않거나 중복되었습니다.")
        if len(payload.items) > 1 and len(scene_ids) != len(payload.items):
            raise ValueError("여러 음악은 각각 다른 장면에 연결해야 합니다.")
    return value.enqueue(pid,payload.model_dump())


@router.delete("/projects/{pid}/jobs/{job_id}")
def delete_failed_job(pid:str,job_id:str,request:Request):
    return studio(request).delete_failed_job(pid,job_id)


@router.post("/jobs/{job_id}/cancel")
def cancel(job_id:str,request:Request):
    studio(request).cancel(job_id)
    return {"cancel_requested":True}


@router.post("/jobs/{job_id}/retry")
def retry(job_id:str,request:Request):
    return studio(request).retry(job_id)

