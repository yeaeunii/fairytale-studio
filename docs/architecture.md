# 로컬 다국어 제작 아키텍처

## 범위와 상태

1단계는 데이터와 UI 기반입니다. API의 생성·가져오기·언어 추가·저장은 실제 SQLite 저장 코드에 연결되어 있지만 실행 검증하지 않았습니다. AI/FFmpeg 작업을 성공한 것처럼 처리하는 가짜 결과나 데모 진행률은 없습니다.

## 처리 흐름

브라우저 Vue → 같은 Origin의 `/api` → FastAPI → SQLite 및 관리 파일 저장소.

개발에서는 Vite 프록시, 배포용 로컬 실행에서는 FastAPI 정적 파일 제공을 사용합니다. SQLite와 파일 작업은 동기 FastAPI 엔드포인트에서 처리합니다. 앞으로 추론은 API 요청 안에서 실행하지 않고 별도 프로세스와 영속 작업 큐로 연결합니다. GPU 작업 동시성은 1로 제한하고 작업 종류가 바뀌면 모델을 해제합니다.

## JSON 계약

- schema_version: `2.0` (이전 단일 언어 설계와 구분)
- project_id: 폴더명으로도 사용하는 ASCII 식별자. UI 생성 시 UUID 기반.
- source_language / target_languages: 원본과 번역 언어. 중복 불가.
- characters: 공통 등장인물. narrator 역할은 정확히 한 명.
- scenes: scene_id·순서·image_path·시각 효과·선택적 장면 음악.
- localized_content: 언어별 제목·설명·voice_bindings·scenes·선택적 music_override.
- localized_content.scenes: 동일한 공유 scene_id 집합을 참조. 대사 수와 dialogue_id는 언어별로 다를 수 있음.
- dialogues: dialogue_id·speaker_id·dialogue·subtitle·spoken_text·emotion·speed·pause_after_ms.
- voice_profile_id: 전역 음성 라이브러리 ID 또는 미지정 null. 같은 프로필을 다른 언어·프로젝트에서 참조 가능.
- music: 공유 원본 BGM용 프롬프트·분위기·seed·instrumental.
- output_settings: 1920×1080 / 30fps / H.264 / AAC / MP4.

ko-KR, en-US, es-ES를 UI의 초기 언어 목록으로 제공하며 API 계약은 BCP-47의 단순 language-region 형태를 허용합니다. 향후 ja-JP, zh-CN 등을 추가할 수 있습니다. 모든 BCP-47 변형을 지원하는 것은 아닙니다. 새 언어 추가는 빈 대사 목록을 만들며 자동 번역하지 않습니다.

이미지 경로는 `images/` 하위의 단일 ASCII 파일명으로 제한합니다. 프로젝트 ID와 이미지 파일명의 Windows 예약 이름은 서버가 추가 거부하며, 프로젝트 ID는 DB에서 대소문자 구분 없이 중복을 검출합니다. 로컬 디렉터리 업로드에서 원본 파일명은 후속 단계에 관리용 파일명으로 변환할 예정입니다. JSON 안의 절대경로, 상위경로 이동, URL을 받아 파일을 읽지 않습니다.

## SQLite v1

`projects.document_json`이 편집 문서의 기준 데이터입니다. `project_languages`, `characters`, `scenes`, `voice_bindings`, `dialogues`는 같은 트랜잭션에서 갱신하는 검색용 정규화 테이블입니다. 직접 수정하지 않습니다. project.json은 DB 커밋 이후 생성하는 복구용 스냅샷으로, 실패하면 DB 저장 완료와 스냅샷 실패를 분리해 표시합니다. 다음 저장 시 다시 갱신합니다.

`revision`을 비교해 여러 탭의 오래된 저장 요청은 409로 거부합니다. 기존 언어의 결과물을 무조건 지우는 cascade는 생성 이력에 두지 않습니다. WAL과 외래키를 활성화하며 현재보다 새로운 DB 버전이면 시작을 거부합니다. 향후 스키마 변경에는 별도 마이그레이션을 추가해야 합니다.

| 테이블 | 목적 |
| --- | --- |
| projects | 기준 문서, revision, 생성·수정 시각 |
| project_languages | 언어별 제목·설명 |
| characters / scenes | 공통 캐릭터·장면 |
| voice_profiles | 재사용 음성 프로필, 참조 언어·텍스트·모델 정보; 후속 기능 |
| voice_bindings | 프로젝트·언어·화자별 요청 프로필 ID |
| dialogues | 언어·장면·화자별 원고 및 표시 순서 |
| assets | 파일 위치·종류·해시·길이; 후속 기능 |
| generations | 언어 범위·입력 해시·모델 버전·요청·결과 파일; 후속 기능 |
| jobs | 생성 작업 상태·진행률·오류; 후속 기능 |
| settings | 기본 내레이터 등 후속 설정 |

voice_bindings.requested_profile_id는 가져온 외부 문서의 미해결 ID도 보존하기 때문에 아직 외래키가 아닙니다. 생성 시작 전 실재하는 전역 프로필로 해석해야 합니다. voice_profiles.reference_asset_id 역시 현재 예약 필드이며 음성 CRUD 추가 시 assets 외래키로 마이그레이션해야 합니다.

## API

모든 API 요청에는 `X-FairyTale-Client: local-web`이 필요합니다. `/api/session`에서 세션 토큰을 받은 뒤 다른 API에 `X-FairyTale-Token`으로 전달합니다. 토큰은 브라우저 메모리에서만 보관합니다.

| 메서드 | 경로 | 역할 |
| --- | --- | --- |
| GET | /api/session | 실행 세션 토큰 |
| GET | /api/health | 기반 API 상태 (AI 상태 아님) |
| GET | /api/schema | 서버 JSON Schema |
| GET | /api/providers | 연결 예정 엔진의 기능 정보 |
| GET / PUT | /api/settings | 현재·다음 시작 저장 경로 |
| GET / POST | /api/projects | 목록 / 신규 프로젝트 |
| POST | /api/projects/import | 검증 후 JSON 등록, 중복 거부 |
| GET / PUT | /api/projects/{id} | 조회 / revision 조건 저장 |
| POST | /api/projects/{id}/languages | 빈 언어 버전 추가 |

## 접근 통제와 파일 처리

실행 스크립트와 Vite는 127.0.0.1에만 바인딩합니다. TrustedHost, Origin 허용 목록, Fetch Metadata 검사, 커스텀 헤더·실행별 토큰을 함께 사용합니다. CORS는 열지 않습니다. API는 JSON만 허용하고 스트림 수신 중 4MiB 제한을 적용합니다. 원격 파일 URL·임의 파일 읽기·셸 명령 실행 API는 없습니다. 같은 PC의 악성 프로세스로부터 보호하는 OS 인증 기능은 아닙니다.

저장 경로 설정은 로컬 사용자가 의도적으로 새 루트를 지정하는 기능입니다. UNC·상대경로·드라이브 루트는 거부합니다. 개별 프로젝트 경로는 resolve 후 저장 루트 내부인지 확인합니다. 이미지·오디오 업로드는 2단계 이후 시그니처·디코딩·크기·해상도·재생 시간·관리 파일명 검증을 거쳐 추가합니다. 파일 서비스는 임의 경로 대신 asset ID를 받아야 합니다. 사용자의 녹음 파일을 외부 서버에 보내지 않습니다.

## AI 연결 방식

providers.py는 Protocol과 요청·결과 DTO만 정의합니다. import만으로 모델을 로드하거나 다운로드하지 않습니다. Qwen과 ACE-Step 구현체 및 설치 승인 흐름은 아직 없습니다. 서버가 반환하는 not_connected는 파일 탐색으로 확인한 미설치 상태가 아닙니다.

Qwen3-TTS Base 0.6B를 첫 복제 후보로 삼습니다. ko-KR → Korean, en-US → English, es-ES → Spanish로 매핑합니다. 같은 한국어 참조 음성을 영어·스페인어 생성에 사용하는 교차 언어 복제가 설계상 가능하나 발음·화자 유사성은 실측 전 보장하지 않습니다. 언어별로 별도 프로필을 선택할 수 있습니다. 감정 지시 지원은 Base 모델에서 false입니다. 속도는 후처리 계획이며 아직 구현되지 않았습니다.

ACE-Step은 가사가 없는 새 BGM을 직접 생성하도록 연결합니다. 라이브러리 음악으로 대체하지 않습니다. 초기 후보 설정은 LM 비활성화·INT8·CPU 오프로딩·배치 1이며 Windows RTX 2050 4GB에서 성공을 보장하지 않습니다. 로컬 모델 디렉터리만 허용하고 모델 누락 시 다운로드를 자동 시작하지 않아야 합니다. 실제 도입 버전의 코드·가중치·의존 모델 라이선스를 승인 전에 다시 고정·기록합니다.

음악 우선순위는 언어별 music_override → 장면별 music → 프로젝트 공통 music입니다. 공통 원본 BGM의 generations.language_code는 null로 저장합니다. 언어별 길이 보정본은 해당 language_code를 가진 별도 asset으로 만들어 공통 원본을 덮어쓰지 않습니다.

캐시 입력은 TTS의 경우 언어·화자 프로필 버전·읽기 텍스트·속도·지원 설정·모델 버전, 음악은 scope·프롬프트·길이·seed·모델 버전을 포함해야 합니다. 자막만 변경하면 TTS는 재생성하지 않습니다. 한 언어의 대사 수정은 다른 언어의 결과를 무효화하지 않습니다. 공유 삽화 수정은 해당 삽화를 사용하는 모든 언어의 영상만 갱신합니다. 향후 작업 완료 시 입력 해시를 재비교해 오래된 작업 결과가 최신 원고를 덮어쓰지 않도록 합니다.

## 영상·실행기 후속 작업

언어별 음성 실제 길이를 측정한 후 장면 길이, 쉼, 전환 겹침, 자막을 하나의 타임라인에서 산출합니다. 공유 BGM은 언어별 길이에 맞춰 반복 크로스페이드·페이드·덕킹을 적용합니다. 원본 음악은 그대로 보존합니다.

출력 예: `projects/<id>/languages/en-US/output/<id>_en-US.mp4`. 다른 위치로 내보내는 기능은 별도 명시적 목적지 선택과 덮어쓰기 확인을 갖춘 후속 API로 구현합니다. 1단계에는 MP4 생성·다운로드·파일 탐색기 실행 기능이 없습니다.

후속 Windows 실행기는 서버 포트 충돌과 준비 상태를 확인한 뒤 브라우저를 열고, 자식 프로세스 종료를 관리하도록 개선합니다. 현재 스크립트는 이미 준비된 Python 환경과 프론트엔드 빌드의 존재만 확인합니다.

## 공식 근거

- Qwen3-TTS 기능·언어·참조 음성 재사용: https://github.com/QwenLM/Qwen3-TTS
- Qwen 0.6B Base 가중치: https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-Base
- ACE-Step 코드: https://github.com/ace-step/ACE-Step-1.5
- ACE-Step 가중치: https://huggingface.co/ACE-Step/Ace-Step1.5
- ACE-Step 저메모리 설정: https://github.com/ace-step/ACE-Step-1.5/blob/main/docs/en/GPU_COMPATIBILITY.md

이전 설계 검토에서 확인한 공식 문서 기준이며, 실제 설치 버전은 아직 정하지 않았습니다.
