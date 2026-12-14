"""Run the CLI scenarios in a disposable Git repository."""

import argparse
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main as cli
from gitgen.ai_client import AIResult, OutputLimitError, PROVIDERS


GIT_IDENTITY = (
    "-c", "user.name=Gitgen Demo", "-c", "user.email=gitgen-demo@example.test",
    "-c", "commit.gpgSign=false",
)
WHY = "요청 값에 상한을 적용하고 기본 한도를 높이기 위해"
TEST_COMMAND = "python3 -c 'from demo_settings import draft_limit; assert draft_limit(100) == 50'"


class DemoError(RuntimeError):
    pass


def _git(*args: str) -> None:
    subprocess.run(
        ("git", *GIT_IDENTITY, *args), check=True, capture_output=True,
        encoding="utf-8", errors="replace",
    )


def _mock_reply(mode: str, max_tokens: int, **_ignored) -> AIResult:
    if mode == "pr":
        text = (
            "TITLE: 초안 항목 수에 상한 적용\nBODY:\n"
            f"## Why\n- {WHY}\n"
            "## What\n- 기본 한도를 50으로 높이고 요청 값에 상한을 적용\n"
            f"## How to Test\n- `{TEST_COMMAND}` 실행"
        )
        return AIResult(text, "stop", None, None)
    if max_tokens == 20:
        return AIResult("TITLE: feat: 초안 항목 수 제한\nBODY:", "length", None, None)
    return AIResult(
        "TITLE: feat: 초안 항목 수 제한 추가\nBODY:\n"
        "- 기본 한도를 50으로 조정\n- 요청 값이 기본 한도를 넘으면 상한을 적용",
        "stop", None, None,
    )


def _case(
    label: str, args: tuple[str, ...], *, live: bool, expect: int = 0,
    generation: bool = False, limit_comparison: bool = False,
) -> None:
    print(f"\n{label}\n$ python3 main.py {shlex.join(args)}", flush=True)
    if live and limit_comparison:
        actual_generate = cli.generate
        empty_at_limit = False

        def track_limit(**options):
            nonlocal empty_at_limit
            try:
                return actual_generate(**options)
            except OutputLimitError:
                empty_at_limit = True
                raise

        with patch.object(cli, "generate", side_effect=track_limit):
            result = cli.main(list(args))
        if result == 1 and empty_at_limit:
            print("[데모] 토큰 상한에 도달해 표시할 초안이 없습니다. PR 시연을 계속합니다.", flush=True)
            return
    elif live and generation:
        result = cli.main(list(args))
    else:
        with patch.object(cli, "generate") as generate:
            result_output = StringIO()
            if generation:
                generate.side_effect = lambda **options: _mock_reply(args[0], **options)
            with redirect_stdout(result_output), redirect_stderr(result_output):
                result = cli.main(list(args))
            output = result_output.getvalue().replace(
                "[INFO] API 호출: 1회", "[INFO] 모의 응답 사용 (실제 API 호출 0회)"
            )
            print(output, end="", flush=True)
            expected_calls = int(generation)
            if generate.call_count != expected_calls:
                raise DemoError(f"예상과 다른 생성 호출 횟수로 종료했습니다 ({generate.call_count}회).")
    if result != expect:
        raise DemoError(f"예상과 다른 종료 코드입니다 ({result}, 예상 {expect}).")


def _run_scenarios(live: bool, api_key: str, step: bool, provider: str) -> None:
    has_case = False
    if provider == "copa":
        commit_cap, pr_cap = "1024", "2048"
        generation_options = ()
    else:
        commit_cap, pr_cap = "250", "750"
        generation_options = ("--model", "gpt-4o-mini", "--temperature", "0.2")

    def run_case(label: str, args: tuple[str, ...], *, expect: int = 0,
                 generation: bool = False, limit_comparison: bool = False) -> None:
        nonlocal has_case
        if step and has_case:
            try:
                input("\nReturn을 누르면 다음 시연을 시작합니다.")
            except EOFError:
                pass
        has_case = True
        command = (args[0], "--provider", provider, *args[1:])
        _case(label, command, live=live, expect=expect, generation=generation,
              limit_comparison=limit_comparison)

    _git("init", "--quiet", "--template=")
    _git("symbolic-ref", "HEAD", "refs/heads/main")
    settings = Path("demo_settings.py")
    settings.write_text("DRAFT_LIMIT = 25\n", encoding="utf-8")
    readme = Path("README.md")
    readme.write_text("# 초안 항목 설정 예제\n", encoding="utf-8")
    _git("add", "--", settings.name, readme.name)
    _git("commit", "--quiet", "-m", "chore: initialize demo fixture")

    run_case("변경 사항 없음", ("commit",))
    untracked = Path("demo-notes.txt")
    untracked.write_text("추적되지 않은 데모 파일입니다.\n", encoding="utf-8")
    run_case("추적되지 않은 파일만 있는 상태", ("commit",))
    untracked.unlink()

    _git("checkout", "--quiet", "-b", "feature/demo")
    settings.write_text(
        "# 데모용 연락처: reviewer@example.test\n"
        "DRAFT_LIMIT = 50\n\n\n"
        "def draft_limit(requested: int = DRAFT_LIMIT) -> int:\n"
        "    return min(requested, DRAFT_LIMIT)\n",
        encoding="utf-8",
    )
    with readme.open("a", encoding="utf-8") as stream:
        stream.write(f"\n## 검증\n\n```sh\n{TEST_COMMAND}\n```\n")
    _git("add", "--", settings.name, readme.name)
    run_case("API 키 누락 (종료 코드 1 예상)", ("commit",), expect=1)
    run_case("안전 모드 미리 보기 (데모용 이메일 1건 마스킹)",
             ("commit", *generation_options, "--max-tokens", commit_cap, "--safe-mode", "--dry-run"))

    os.environ["AI_API_KEY"] = api_key if live else "offline-demo-placeholder"
    run_case(f"커밋 초안 · max_tokens={commit_cap}",
             ("commit", *generation_options, "--max-tokens", commit_cap), generation=True)
    limit_label = "실제 응답" if live else "잘림 모의 응답"
    run_case(f"동일 diff로 토큰 제한 비교 · max_tokens=20 ({limit_label})",
             ("commit", *generation_options, "--max-tokens", "20"),
             generation=True, limit_comparison=True)

    _git("commit", "--quiet", "-m", "feat: cap demo draft limit")
    run_case("PR 초안 · main 기준으로 비교",
             ("pr", "--base", "main", "--why", WHY, *generation_options, "--max-tokens", pr_cap),
             generation=True)


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="./demo.sh", description="임시 Git 저장소에서 커밋·PR 초안 기능을 시연합니다.",
        allow_abbrev=False,
    )
    parser.add_argument("--live", action="store_true", help="기존 AI_API_KEY로 API를 최대 3회 호출")
    parser.add_argument("--step", action="store_true", help="터미널에서 Return을 눌러 시연을 한 단계씩 진행")
    parser.add_argument("--provider", choices=PROVIDERS, default="openai",
                        help="API 제공자 선택 (기본값: openai)")
    args = parser.parse_args()
    if shutil.which("git") is None:
        print("Git을 설치하고 git을 PATH에 추가하세요.", file=sys.stderr)
        return 1

    api_key = os.environ.get("AI_API_KEY", "").strip()
    key_type = "Codyssey CoPA 가상 키" if args.provider == "copa" else "OpenAI 프로젝트 API 키"
    if args.live and not api_key:
        print(f"선택한 제공자에 맞는 {key_type}를 AI_API_KEY로 설정하세요.", file=sys.stderr)
        return 1

    if args.live:
        print(f"[데모] {PROVIDERS[args.provider]} 주소에 {key_type}로 최대 3회 요청합니다.", flush=True)
    else:
        print("[데모] 고정된 모의 응답을 사용합니다. 실제 API 요청은 0회입니다.", flush=True)

    project_settings = {"AI_API_KEY", "AI_PROVIDER", "AI_MODEL", "AI_TEMPERATURE", "AI_MAX_TOKENS"}
    isolated_env = {
        name: value for name, value in os.environ.items()
        if not name.startswith("GIT_") and name not in project_settings
    }
    isolated_env.update(
        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ATTR_NOSYSTEM="1"
    )
    original_dir = Path.cwd()
    try:
        with (
            TemporaryDirectory(prefix="gitgen-fixture-") as fixture,
            patch.dict(os.environ, isolated_env, clear=True),
        ):
            try:
                os.chdir(fixture)
                _run_scenarios(args.live, api_key, args.step and sys.stdin.isatty(), args.provider)
            finally:
                os.chdir(original_dir)
    except subprocess.CalledProcessError as error:
        print(f"[데모 오류] 임시 저장소에서 Git 명령이 실패했습니다. {error.stderr.strip()}", file=sys.stderr)
        return 1
    except (DemoError, OSError) as error:
        print(f"[데모 오류] {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n데모를 종료했습니다.", file=sys.stderr)
        return 130

    print("\n데모를 완료했습니다. 임시 저장소를 정리했습니다.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
