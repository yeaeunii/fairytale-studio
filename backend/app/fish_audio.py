"""Developer REST API only; never fall back to a paid model."""
import json
import re
import time
import httpx

from .credentials import read_key
from . import media

MODEL = "s2.1-pro-free"
BASE = "https://api.fish.audio"


def headers():
    key = read_key()
    if not key:
        raise ValueError("Fish Audio API Key를 설정에서 등록하세요.")
    return {"Authorization": f"Bearer {key}", "model": MODEL}


def check(response):
    if response.is_success:
        return
    messages = {400: "요청이 거절되었습니다 (HTTP 400). 목소리 ID와 음성 설정을 확인하세요.",
                401: "API Key 인증에 실패했습니다. 키를 변경하세요.",
                402: "계정 이용 조건 또는 잔액을 확인하세요. 유료 모델로 전환하지 않았습니다.",
                403: "이 목소리 또는 API에 접근할 권한이 없습니다.",
                404: "목소리를 찾을 수 없습니다.",
                422: "음성 설정이나 대사를 확인하세요.",
                429: "요청 한도를 초과했습니다. 잠시 후 다시 요청하세요."}
    fallback = messages.get(response.status_code, f"서비스 요청 실패 (HTTP {response.status_code}). 잠시 후 다시 요청하세요.")
    detail = None
    try:
        raw = b""
        for chunk in response.iter_bytes():
            raw += chunk[:4096 - len(raw)]
            if len(raw) >= 4096:
                break
        data = json.loads(raw)
        if isinstance(data, dict):
            for field in ("reason", "detail", "message", "error"):
                value = data.get(field)
                if isinstance(value, str) and value.strip():
                    detail = value.strip()
                    break
                if isinstance(value, list):
                    parts = [item.get("msg") for item in value if isinstance(item, dict) and isinstance(item.get("msg"), str)]
                    if parts:
                        detail = "; ".join(parts)
                        break
    except (ValueError, httpx.HTTPError):
        pass
    if detail:
        key = read_key()
        if key:
            detail = detail.replace(key, "[비공개]")
        detail = re.sub(r"(?i)(?:bearer\s+)?sk-fish-[a-z0-9_-]+", "[비공개]", detail)
        detail = re.sub(r"[\x00-\x1f\x7f]+", " ", detail)[:300]
    raise ValueError(f"Fish Audio: {fallback}" + (f" 상세: {detail}" if detail else ""))


def models(title="", language="", own=False, page=1):
    try:
        with httpx.Client(timeout=20, follow_redirects=False) as client:
            params = {"self": str(own).lower(), "page_size": 20, "page_number": page}
            if title:
                params["title"] = title
            if language:
                params["language"] = language
            response = client.get(BASE + "/model", headers=headers(), params=params)
            check(response)
            data = response.json()
            return {"items": [{"id": item["_id"], "name": item.get("title", ""), "languages": item.get("languages", [])}
                              for item in data.get("items", [])], "total": data.get("total", 0)}
    except (httpx.HTTPError, ValueError) as error:
        if isinstance(error, httpx.HTTPError):
            raise ValueError("Fish Audio에 연결하지 못했습니다. 네트워크 상태를 확인하세요.") from None
        raise


def effective_options(profile, line):
    if line.get("fish_options"):
        return line["fish_options"]
    options = dict(profile["fish_options"])
    if line.get("emotion") and line["emotion"] != "neutral":
        options["emotion"] = line["emotion"]
    if line.get("speed", 1) != 1:
        options["speed"] = line["speed"]
    return options


def request_body(profile, line):
    options = effective_options(profile, line)
    cues = [options.get("emotion", ""), options.get("style", ""), options.get("instruction", "")]
    prefix = " ".join(f"[{cue.replace('[', '').replace(']', '')}]" for cue in cues if cue and cue != "neutral")
    text = line.get("spoken_text") or line["dialogue"]
    body = {"text": (prefix + " " + text).strip(),
            "prosody": {"speed": options["speed"], "volume": options["volume"], "normalize_loudness": options["normalize_loudness"]},
            "temperature": options["temperature"], "top_p": options["top_p"],
            "format": options["format"], "sample_rate": options["sample_rate"]}
    if profile.get("reference_id"):
        body["reference_id"] = profile["reference_id"]
    return body


def generate(body, destination, cancel):
    started = time.monotonic()
    try:
        with httpx.Client(timeout=httpx.Timeout(20, connect=10), follow_redirects=False) as client:
            with client.stream("POST", BASE + "/v1/tts", headers=headers(), json=body) as response:
                check(response)
                size = 0
                with destination.open("wb") as output:
                    for chunk in response.iter_bytes():
                        if cancel.is_set():
                            raise media.Cancelled()
                        if time.monotonic() - started > 180:
                            raise ValueError("Fish Audio 생성 제한 시간(180초)을 초과했습니다.")
                        size += len(chunk)
                        if size > 64 * 1024 * 1024:
                            raise ValueError("Fish Audio 음성 크기 제한을 초과했습니다. 대사를 나누세요.")
                        output.write(chunk)
                if not size:
                    raise ValueError("Fish Audio가 빈 음성을 반환했습니다.")
    except httpx.HTTPError:
        raise ValueError("Fish Audio 통신이 중단되었습니다. 네트워크 상태를 확인하고 다시 요청하세요.") from None
    finally:
        if cancel.is_set():
            destination.unlink(missing_ok=True)
