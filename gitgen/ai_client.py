from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import requests


PROVIDERS = {
    "openai": "https://api.openai.com/v1/chat/completions",
    "copa": "https://copa.codyssey.kr/v1/chat/completions",
}
_TIMEOUT = (10, 60)
_HTTP_ERRORS = {
    400: "API 요청 옵션이 올바르지 않습니다. 모델이 temperature와 출력 토큰 제한을 지원하는지 확인하세요.",
    403: "API 접근 권한이 없습니다. 프로젝트 권한과 지역 제한을 확인하세요.",
    404: "API에서 모델을 찾을 수 없습니다. --model 값과 모델 접근 권한을 확인하세요.",
    429: "API 요청 한도를 초과했습니다. 잠시 후 다시 실행하거나 사용량과 결제 상태를 확인하세요.",
}
_UNAUTHORIZED = {
    "openai": "OpenAI 인증에 실패했습니다. AI_API_KEY에 설정한 OpenAI 키 값과 만료 여부를 확인하세요.",
    "copa": "Codyssey CoPA 인증에 실패했습니다. CoPA에서 발급한 가상 키 값과 만료 여부를 확인하세요.",
}


class APIError(RuntimeError):
    """An API failure that can be shown without including request data."""


class OutputLimitError(APIError):
    """The model exhausted its output budget before returning draft text."""


@dataclass(frozen=True)
class AIResult:
    text: str
    finish_reason: str | None
    prompt_tokens: int | None
    completion_tokens: int | None


def _token_count(usage: dict[str, object], name: str) -> int | None:
    value = usage.get(name)
    return value if type(value) is int and value >= 0 else None


def _parse_result(response: requests.Response) -> AIResult:
    try:
        payload = response.json()
    except ValueError:
        raise APIError("API 응답을 JSON으로 읽을 수 없습니다.") from None

    choices = payload.get("choices") if isinstance(payload, dict) else None
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise APIError("API 응답에 생성 결과가 없습니다. 응답 형식을 확인하세요.")

    choice = choices[0]
    message = choice.get("message")
    finish_reason = choice.get("finish_reason")
    if not isinstance(message, dict) or (
        finish_reason is not None and not isinstance(finish_reason, str)
    ):
        raise APIError("API 응답의 생성 결과 형식이 올바르지 않습니다.")
    if message.get("refusal") or finish_reason == "content_filter":
        raise APIError("모델이 초안 생성을 거절했습니다. 전송할 변경 내용을 확인하세요.")
    if finish_reason in {"tool_calls", "function_call"}:
        raise APIError("모델이 초안 대신 도구 호출을 요청했습니다. --model 값을 확인하세요.")

    content = message.get("content")
    if content is not None and not isinstance(content, str):
        raise APIError("API 응답의 초안 텍스트 형식이 올바르지 않습니다.")
    if not content or not content.strip():
        if finish_reason == "length":
            raise OutputLimitError("출력 토큰 한도에 도달해 초안이 비었습니다. --max-tokens 값을 높여 보세요.")
        raise APIError("API가 빈 초안을 반환했습니다. 잠시 후 다시 실행해 보세요.")

    usage = payload.get("usage")
    if not isinstance(usage, dict):
        usage = {}
    return AIResult(
        text=content.strip(),
        finish_reason=finish_reason,
        prompt_tokens=_token_count(usage, "prompt_tokens"),
        completion_tokens=_token_count(usage, "completion_tokens"),
    )


def generate(
    *,
    api_key: str,
    model: str,
    temperature: float | None,
    max_tokens: int,
    system: str,
    user: str,
    provider: str = "openai",
) -> AIResult:
    endpoint = PROVIDERS.get(provider)
    if endpoint is None:
        raise APIError("지원되는 API 제공자를 선택하세요. openai 또는 copa를 사용할 수 있습니다.")

    api_key = api_key.strip()
    if not api_key:
        raise APIError("AI_API_KEY 환경변수가 설정되지 않았습니다.")
    if any(not 33 <= ord(character) <= 126 for character in api_key):
        raise APIError("AI_API_KEY 형식이 올바르지 않습니다. 공백과 특수 제어 문자를 확인하세요.")

    try:
        import requests
    except ModuleNotFoundError:
        raise APIError("HTTP 라이브러리를 설치하세요. python -m pip install -r requirements.txt") from None

    payload = {
        "model": model,
        "max_completion_tokens": max_tokens,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    if temperature is not None:
        payload["temperature"] = temperature
    if provider == "openai":
        payload["store"] = False

    try:
        response = requests.post(
            endpoint,
            headers={"Authorization": f"Bearer {api_key}"},
            json=payload,
            timeout=_TIMEOUT,
            allow_redirects=False,
        )
    except requests.exceptions.Timeout:
        raise APIError("API 연결 또는 응답 시간이 초과되었습니다. 네트워크를 확인한 뒤 다시 실행하세요.") from None
    except requests.exceptions.ConnectionError:
        raise APIError("API 서버에 연결할 수 없습니다. 네트워크를 확인한 뒤 다시 실행하세요.") from None
    except requests.exceptions.RequestException:
        raise APIError("API 요청을 처리하지 못했습니다. 네트워크와 모델 설정을 확인하세요.") from None

    status = response.status_code
    if status == 401:
        raise APIError(f"(HTTP 401) {_UNAUTHORIZED[provider]}")
    if status in _HTTP_ERRORS:
        raise APIError(f"(HTTP {status}) {_HTTP_ERRORS[status]}")
    if 500 <= status < 600:
        raise APIError(f"(HTTP {status}) API 서버 오류입니다. 잠시 후 다시 실행하세요.")
    if not 200 <= status < 300:
        raise APIError(f"(HTTP {status}) API 서버가 예상하지 못한 상태 코드를 반환했습니다.")
    return _parse_result(response)
