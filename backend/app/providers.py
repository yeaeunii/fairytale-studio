"""Contracts only: no model loading, download, or fabricated generation results."""
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol


LANGUAGE_MAP = {"ko-KR": "Korean", "en-US": "English", "es-ES": "Spanish"}


@dataclass(frozen=True)
class Capabilities:
    provider_id: str
    languages: tuple[str, ...]
    voice_cloning: bool = False
    instruction_control: bool = False
    instrumental: bool = False


@dataclass(frozen=True)
class SpeechRequest:
    project_id: str
    language_code: str
    scene_id: str
    dialogue_id: str
    text: str
    voice_profile_id: str
    model_revision: str
    speed: float = 1.0
    emotion: str = "neutral"


@dataclass(frozen=True)
class MusicRequest:
    project_id: str
    language_code: str | None  # None = shared original music, before duration adjustment
    scene_id: str | None
    prompt: str
    seconds: float
    seed: int
    model_revision: str
    instrumental: bool = True


@dataclass(frozen=True)
class GenerationResult:
    path: Path
    duration_ms: int
    model_id: str
    model_revision: str
    input_hash: str


class SpeechProvider(Protocol):
    def capabilities(self) -> Capabilities: ...
    def availability(self, model_root: Path) -> dict: ...
    def generate(self, request: SpeechRequest, output: Path, progress: Callable[[float], None]) -> GenerationResult: ...
    def cancel(self) -> None: ...
    def unload(self) -> None: ...


class MusicProvider(Protocol):
    def capabilities(self) -> Capabilities: ...
    def availability(self, model_root: Path) -> dict: ...
    def generate(self, request: MusicRequest, output: Path, progress: Callable[[float], None]) -> GenerationResult: ...
    def cancel(self) -> None: ...
    def unload(self) -> None: ...


PROVIDER_CATALOG = [
    {"id": "qwen3-tts-base-0.6b", "name": "Qwen3-TTS 0.6B Base", "kind": "speech", "status": "not_connected", "voice_cloning": True, "instruction_control": False, "languages": list(LANGUAGE_MAP), "note": "참조 음성 복제 후보. 감정 지시 미지원. 교차 언어 발음·4GB GPU 성능 미검증."},
    {"id": "ace-step-1.5", "name": "ACE-Step 1.5", "kind": "music", "status": "not_connected", "instrumental": True, "note": "로컬 AI 음악 생성 예정. LM 비활성화·INT8·CPU 오프로딩 검토. 모델 다운로드 및 실행 미수행."},
]
