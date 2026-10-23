"""The import contract. No inference libraries are imported by this module."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Identifier = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")]
Language = Annotated[str, Field(pattern=r"^[a-z]{2,3}-[A-Z]{2}$")]
Text = Annotated[str, Field(min_length=1, max_length=10000)]
WINDOWS_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Character(StrictModel):
    character_id: Identifier
    name: Annotated[str, Field(min_length=1, max_length=100)]
    role: Literal["narrator", "character"] = "character"


class Music(StrictModel):
    music_prompt: Annotated[str, Field(max_length=2000)] = ""
    mood_tags: list[Annotated[str, Field(max_length=80)]] = Field(default_factory=list, max_length=20)
    instrumental: Literal[True] = True
    seed: int = Field(default=1042, ge=0, le=2147483647)


class Scene(StrictModel):
    scene_id: Identifier
    order: int = Field(ge=1, le=1000)
    image_path: Annotated[str, Field(pattern=r"^images/[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}\.(png|jpg|jpeg|webp)$")]
    motion: Literal["none", "zoom_in", "zoom_out", "pan_left", "pan_right"] = "zoom_in"
    transition_ms: int = Field(default=500, ge=0, le=3000)
    music: Music | None = None

    @field_validator("image_path")
    @classmethod
    def safe_filename(cls, value: str) -> str:
        if value.split("/")[-1].split(".")[0].lower() in WINDOWS_RESERVED:
            raise ValueError("Windows 예약 파일명은 사용할 수 없습니다.")
        return value


class FishOptions(StrictModel):
    emotion: str = Field(default="neutral", max_length=100)
    style: str = Field(default="", max_length=100)
    instruction: str = Field(default="", max_length=2000)
    speed: float = Field(default=1, ge=0.5, le=2)
    volume: float = Field(default=0, ge=-20, le=20)
    normalize_loudness: bool = True
    temperature: float = Field(default=0.7, ge=0, le=1)
    top_p: float = Field(default=0.7, ge=0, le=1)
    format: Literal["wav", "pcm", "mp3", "opus"] = "wav"
    sample_rate: Literal[8000, 16000, 24000, 32000, 44100, 48000] = 44100

    @model_validator(mode="after")
    def compatible_audio_format(self):
        rates = {"wav": {8000, 16000, 24000, 32000, 44100},
                 "pcm": {8000, 16000, 24000, 32000, 44100},
                 "mp3": {32000, 44100}, "opus": {48000}}
        if self.sample_rate not in rates[self.format]:
            raise ValueError("출력 형식에 맞는 샘플레이트를 선택하세요.")
        return self


class Dialogue(StrictModel):
    fish_options: FishOptions | None = None
    dialogue_id: Identifier
    speaker_id: Identifier
    dialogue: Text
    subtitle: Annotated[str, Field(max_length=10000)] = ""
    spoken_text: Annotated[str, Field(max_length=10000)] | None = None
    emotion: Annotated[str, Field(max_length=100)] = "neutral"
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    pause_after_ms: int = Field(default=300, ge=0, le=10000)
    subtitle_offset_ms: int = Field(default=0, ge=-5000, le=5000)


class LocalizedScene(StrictModel):
    scene_id: Identifier
    dialogues: list[Dialogue] = Field(default_factory=list, max_length=1000)
    music_asset_id: Identifier | None = None
    music_disabled: bool = False


class VoiceBinding(StrictModel):
    fish_profile_id: Identifier | None = None
    speaker_id: Identifier
    voice_profile_id: Identifier | None = None


class LocalizedContent(StrictModel):
    speech_provider: Literal["local-qwen", "fish-audio"] = "local-qwen"
    language_code: Language
    title: Annotated[str, Field(min_length=1, max_length=200)]
    description: Annotated[str, Field(max_length=5000)] = ""
    voice_bindings: list[VoiceBinding] = Field(default_factory=list, max_length=100)
    scenes: list[LocalizedScene] = Field(default_factory=list, max_length=1000)
    music_override: Music | None = None
    music_asset_id: Identifier | None = None


class OutputSettings(StrictModel):
    width: Literal[1920] = 1920
    height: Literal[1080] = 1080
    fps: Literal[30] = 30
    video_codec: Literal["h264"] = "h264"
    audio_codec: Literal["aac"] = "aac"
    container: Literal["mp4"] = "mp4"
    subtitles: Literal["burn_in", "sidecar", "none"] = "burn_in"
    subtitle_style: Literal["cozy", "highlight"] = "cozy"
    subtitle_font: Literal["Malgun Gothic", "Noto Sans CJK KR", "Arial"] = "Malgun Gothic"
    subtitle_size: int = Field(default=38, ge=24, le=64)
    subtitle_margin_v: int = Field(default=90, ge=40, le=250)


def unique(values: list, label: str) -> None:
    if len(values) != len(set(values)):
        raise ValueError(f"{label}: 중복 값이 있습니다.")


class ProjectDocument(StrictModel):
    schema_version: Literal["2.0"] = "2.0"
    project_id: Identifier
    source_language: Language = "ko-KR"
    target_languages: list[Language] = Field(default_factory=list, max_length=20)
    characters: list[Character] = Field(min_length=1, max_length=100)
    scenes: list[Scene] = Field(default_factory=list, max_length=1000)
    music: Music = Field(default_factory=Music)
    localized_content: list[LocalizedContent] = Field(min_length=1, max_length=21)
    output_settings: OutputSettings = Field(default_factory=OutputSettings)

    @field_validator("project_id")
    @classmethod
    def safe_project_id(cls, value: str) -> str:
        if value.lower() in WINDOWS_RESERVED:
            raise ValueError("Windows 예약 이름은 프로젝트 ID로 사용할 수 없습니다.")
        return value

    @model_validator(mode="after")
    def references(self):
        languages = [self.source_language, *self.target_languages]
        unique(languages, "언어")
        actual = [item.language_code for item in self.localized_content]
        unique(actual, "언어별 콘텐츠")
        if set(actual) != set(languages):
            raise ValueError("원본·대상 언어와 localized_content의 언어가 일치해야 합니다.")
        speakers = [item.character_id for item in self.characters]
        scene_ids = [item.scene_id for item in self.scenes]
        unique(speakers, "화자 ID")
        unique(scene_ids, "장면 ID")
        unique([item.order for item in self.scenes], "장면 순서")
        if sum(item.role == "narrator" for item in self.characters) != 1:
            raise ValueError("내레이터는 한 명이어야 합니다.")
        for localized in self.localized_content:
            unique([item.scene_id for item in localized.scenes], "언어별 장면 ID")
            if set(item.scene_id for item in localized.scenes) != set(scene_ids):
                raise ValueError(f"{localized.language_code}: 공유 장면과 언어별 장면이 일치해야 합니다.")
            bound = [item.speaker_id for item in localized.voice_bindings]
            unique(bound, "음성 연결 화자")
            if set(bound) != set(speakers):
                raise ValueError("모든 화자에 음성 연결 항목이 필요합니다. 미지정 음성은 null로 입력하세요.")
            ids = []
            for scene in localized.scenes:
                for line in scene.dialogues:
                    ids.append(line.dialogue_id)
                    if line.speaker_id not in speakers:
                        raise ValueError(f"알 수 없는 화자: {line.speaker_id}")
            unique(ids, f"{localized.language_code} 대사 ID")
        return self


class CreateProject(StrictModel):
    title: Annotated[str, Field(min_length=1, max_length=200)]
    source_language: Language = "ko-KR"


class SaveProject(StrictModel):
    revision: int = Field(ge=1)
    document: ProjectDocument


class AddLanguage(StrictModel):
    revision: int = Field(ge=1)
    language_code: Language
    title: Annotated[str, Field(min_length=1, max_length=200)]


class StorageSettings(StrictModel):
    data_root: Annotated[str, Field(min_length=1, max_length=500)]
    model_root: Annotated[str, Field(min_length=1, max_length=500)]
