"""Git 변경을 읽어 커밋 메시지 또는 PR 초안을 출력합니다."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from gitgen.ai_client import APIError, PROVIDERS, generate
from gitgen.formatter import format_draft
from gitgen.git_collector import GitError, collect_changes
from gitgen.prompt_builder import build_prompt
from gitgen.safe_mode import prepare_context
from gitgen.validator import validate_draft


@dataclass(frozen=True)
class Settings:
    provider: str
    model: str
    temperature: float | None
    max_tokens: int


def _model(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]*", value.strip()):
        raise ValueError("유효한 모델 ID를 입력하세요.")
    return value.strip()


def _temperature(value: str | float) -> float:
    number = float(value)
    if isinstance(value, bool) or not 0 <= number <= 2:
        raise ValueError("temperature는 0 이상 2 이하의 수여야 합니다.")
    return number


def _max_tokens(value: str | int) -> int:
    if type(value) not in (str, int):
        raise ValueError("max_tokens는 양의 정수여야 합니다.")
    number = int(value)
    if number < 1:
        raise ValueError("max_tokens는 양의 정수여야 합니다.")
    return number


OPTIONS = (
    ("model", "AI_MODEL", _model),
    ("temperature", "AI_TEMPERATURE", _temperature),
    ("max_tokens", "AI_MAX_TOKENS", _max_tokens),
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    commit = commands.add_parser("commit", help="커밋 메시지 초안 생성")
    pr = commands.add_parser("pr", help="PR 제목과 본문 초안 생성")
    pr.add_argument("--base", help="PR 비교 기준 브랜치 또는 커밋")
    for command in (commit, pr):
        command.add_argument("--provider", choices=PROVIDERS, help="API 제공자 (기본 openai, 교육장 copa)")
        command.add_argument("--model", type=_model, help="API 제공자의 모델 ID")
        command.add_argument("--temperature", type=_temperature, help="샘플링 온도 (0~2)")
        command.add_argument("--max-tokens", type=_max_tokens, help="출력 토큰 상한")
        command.add_argument("--why", help="변경 이유")
        command.add_argument("--dry-run", action="store_true", help="API 호출 없이 설정과 전송 요약 확인")
        command.add_argument(
            "--safe-mode", action=argparse.BooleanOptionalAction, default=True,
            help="민감정보 마스킹 및 diff 전송량 제한 (기본 켜짐)",
        )
    return parser


def _read_config(root: Path) -> dict:
    try:
        config = json.loads((root / ".ai-gitgen.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise ValueError(".ai-gitgen.json을 읽을 수 없습니다. UTF-8 JSON 형식을 확인하세요.") from error
    if not isinstance(config, dict):
        raise ValueError(".ai-gitgen.json에는 JSON 객체를 입력하세요.")
    if config.keys() - {name for name, _, _ in OPTIONS}:
        raise ValueError(".ai-gitgen.json은 model, temperature, max_tokens만 지원합니다.")
    return config


def _settings(args: argparse.Namespace, root: Path) -> Settings:
    provider = args.provider or os.environ.get("AI_PROVIDER", "openai")
    if provider not in PROVIDERS:
        raise ValueError("AI_PROVIDER는 openai 또는 copa로 설정하세요.")
    config = _read_config(root)
    if provider == "copa":
        defaults = ("gpt-5.5", None, 1024 if args.mode == "commit" else 2048)
    else:
        temperature, max_tokens = (0.2, 250) if args.mode == "commit" else (0.4, 750)
        defaults = ("gpt-4o-mini", temperature, max_tokens)
    resolved = {}
    for (name, environment, convert), default in zip(OPTIONS, defaults):
        cli_value = getattr(args, name)
        if cli_value is not None:
            resolved[name] = cli_value
            continue
        if environment not in os.environ and name not in config:
            resolved[name] = default
            continue
        raw = os.environ.get(environment, config.get(name))
        try:
            resolved[name] = convert(raw)
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError(f"{name} 설정값이 올바르지 않습니다. {environment}와 .ai-gitgen.json을 확인하세요.") from error
    return Settings(provider=provider, **resolved)


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        changes = collect_changes(args.mode, getattr(args, "base", None))
    except GitError as error:
        print(f"[ERROR] {error}", file=sys.stderr)
        return 1

    for notice in changes.notices:
        print(f"[INFO] {notice}", file=sys.stderr)
    if changes.untracked_count:
        print(f"[INFO] 추적되지 않은 파일 {changes.untracked_count}개는 제외했습니다. 새 파일을 포함하려면 git add를 실행하세요.", file=sys.stderr)
    if not changes.diff:
        if not changes.untracked_count:
            print("변경 사항이 없습니다.")
        return 0

    try:
        settings = _settings(args, changes.root)
    except ValueError as error:
        print(f"[ERROR] {error}", file=sys.stderr)
        return 2

    context = prepare_context(changes.branch, changes.files, changes.diff, args.why, enabled=args.safe_mode)
    if args.safe_mode:
        print(
            f"[INFO] 안전 모드: {context.masked_count}건 마스킹, "
            f"{context.excluded_count}개 파일 제외, {context.omitted_lines}줄 생략",
            file=sys.stderr,
        )
        for note in context.notes:
            print(f"[INFO] {note}", file=sys.stderr)
    if not context.diff:
        print("안전 모드 적용 후 전송할 변경 사항이 없습니다.")
        return 0

    if args.dry_run:
        display_temperature = "공급자 기본값" if settings.temperature is None else f"{settings.temperature:g}"
        print(f"수집 범위: {changes.source}")
        print(f"공급자: {settings.provider}")
        print(f"요청 주소: {PROVIDERS[settings.provider]}")
        print(f"모델: {settings.model}")
        print(f"temperature: {display_temperature}")
        print(f"max_tokens: {settings.max_tokens}")
        print(f"안전 모드: {'켜짐' if args.safe_mode else '꺼짐'}")
        print(f"전송 예정: 파일 경로 {len(context.files)}개, diff {len(context.diff.splitlines())}줄")
        print("API 호출: 0회")
        return 0

    api_key = os.environ.get("AI_API_KEY", "").strip()
    if not api_key:
        key_source = "Codyssey CoPA 가상 키" if settings.provider == "copa" else "OpenAI API 키"
        print(f"[ERROR] {key_source}를 AI_API_KEY 환경변수에 설정하세요. 설정 예시는 README에 있습니다.", file=sys.stderr)
        return 1

    prompt = build_prompt(args.mode, context.branch, context.files, context.diff, context.why)
    system = prompt.system
    if context.excluded_count or context.omitted_lines:
        system += "\n전송 제한이 적용되었으므로 보이는 변경 범위만 요약하세요."
    try:
        result = generate(
            api_key=api_key, model=settings.model, temperature=settings.temperature,
            max_tokens=settings.max_tokens, system=system, user=prompt.user,
            provider=settings.provider,
        )
    except APIError as error:
        print(f"[ERROR] {error}", file=sys.stderr)
        return 1

    draft = validate_draft(args.mode, result.text, context.why)
    print(format_draft(args.mode, draft))
    if result.finish_reason == "length":
        print("[WARN] 출력 토큰 상한에서 응답이 잘렸습니다. 초안을 검토하거나 --max-tokens를 높여 다시 실행하세요.", file=sys.stderr)
    for warning in draft.warnings:
        print(f"[WARN] {warning}", file=sys.stderr)
    usage = ""
    if result.prompt_tokens is not None and result.completion_tokens is not None:
        usage = f" · 입력 {result.prompt_tokens} / 출력 {result.completion_tokens} 토큰"
    print(f"[INFO] API 호출: 1회{usage}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
