import contextlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest import mock

import requests

from main import main


class GitgenCliTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.repository = Path(workspace.name)
        self.git("init", "--initial-branch=main")
        self.git("config", "user.name", "CLI Test")
        self.git("config", "user.email", "cli-test@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.autocrlf", "false")
        self.write_file("notes.txt", "original notes\n")
        self.git("add", "notes.txt")
        self.git("commit", "-m", "initial fixture")

    def git(self, *args):
        return subprocess.run(
            ["git", *args], cwd=self.repository, check=True, capture_output=True
        ).stdout

    def write_file(self, name, content):
        (self.repository / name).write_text(content, encoding="utf-8")

    def snapshot(self):
        return (
            self.git("rev-parse", "HEAD"),
            self.git("status", "--porcelain", "-z"),
            self.git("diff", "--cached", "--no-color"),
            self.git("diff", "--no-color"),
        )

    def run_cli(
        self, *arguments, key="fixture-api-key", response_text=None, settings=None,
        http_status=200, finish_reason="stop",
    ):
        environment = {
            name: value for name, value in os.environ.items()
            if not name.startswith("AI_") and name != "OPENAI_API_KEY"
        }
        if key is not None:
            environment["AI_API_KEY"] = key
        environment.update(settings or {})

        response = requests.Response()
        response.status_code = http_status
        response.encoding = "utf-8"
        if http_status >= 400:
            payload = {"error": {"message": response_text}}
        else:
            payload = {
                "choices": [{"message": {"content": response_text}, "finish_reason": finish_reason}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 25},
            }
        response._content = json.dumps(payload).encode("utf-8")
        output = io.StringIO()
        errors = io.StringIO()
        starting_directory = Path.cwd()
        try:
            os.chdir(self.repository)
            with (
                mock.patch.dict(os.environ, environment, clear=True),
                mock.patch.object(requests.Session, "request", return_value=response) as send,
                contextlib.redirect_stdout(output),
                contextlib.redirect_stderr(errors),
            ):
                try:
                    status = main(list(arguments))
                except SystemExit as error:
                    status = error.code
        finally:
            os.chdir(starting_directory)
        return status, output.getvalue(), errors.getvalue(), send

    def test_clean_and_untracked_repositories_skip_the_api(self):
        status, output, errors, send = self.run_cli("commit")
        self.assertEqual(status, 0, errors)
        self.assertIn("변경 사항이 없습니다", output + errors)
        send.assert_not_called()

        self.write_file("새 파일.txt", "untracked content\n")
        before = self.snapshot()
        status, output, errors, send = self.run_cli("commit")

        self.assertEqual(status, 0, errors)
        self.assertIn("git add", output + errors)
        self.assertEqual(before, self.snapshot())
        send.assert_not_called()

    def test_missing_api_key_with_changes_skips_the_api(self):
        self.write_file("notes.txt", "edited notes\n")
        status, output, errors, send = self.run_cli("commit", key=None)

        self.assertEqual(status, 1)
        self.assertIn("AI_API_KEY", output + errors)
        send.assert_not_called()

    def test_dry_run_reports_options_without_credentials_or_diff(self):
        secret = "personal-contact@example.invalid"
        self.write_file("notes.txt", f"{secret}\n")
        status, output, errors, send = self.run_cli(
            "commit", "--dry-run", "--safe-mode", "--model", "demo-model",
            "--temperature", "0.7", "--max-tokens", "120", key=None,
        )

        self.assertEqual(status, 0, errors)
        self.assertIn("모델: demo-model", output)
        self.assertIn("temperature: 0.7", output)
        self.assertIn("max_tokens: 120", output)
        self.assertIn("API 호출: 0회", output)
        self.assertNotIn(secret, output + errors)
        send.assert_not_called()

    def test_commit_uses_requested_options_and_preserves_git_state(self):
        self.write_file("notes.txt", "staged update\n")
        self.git("add", "notes.txt")
        self.write_file("notes.txt", "unstaged update\n")
        before = self.snapshot()

        status, output, errors, send = self.run_cli(
            "commit", "--model", "test-model", "--temperature", "0.8", "--max-tokens", "99",
            response_text="TITLE: docs: 메모 수정\nBODY:\n- 스테이징된 메모 수정",
            settings={"AI_MODEL": "environment-model", "AI_TEMPERATURE": "0.1", "AI_MAX_TOKENS": "456"},
        )

        self.assertEqual(status, 0, errors)
        self.assertIn("docs: 메모 수정", output)
        send.assert_called_once()
        request = send.call_args.kwargs
        self.assertEqual(request["url"], "https://api.openai.com/v1/chat/completions")
        self.assertEqual(request["headers"]["Authorization"], "Bearer fixture-api-key")
        self.assertEqual(request["json"]["model"], "test-model")
        self.assertEqual(request["json"]["temperature"], 0.8)
        self.assertEqual(request["json"]["max_completion_tokens"], 99)
        self.assertIs(request["json"]["store"], False)
        context = json.loads(request["json"]["messages"][1]["content"])
        self.assertIn("+staged update", context["diff"])
        self.assertNotIn("unstaged update", context["diff"])
        self.assertEqual(before, self.snapshot())
        self.assertNotIn("fixture-api-key", output + errors)

    def test_copa_sends_course_defaults_to_the_course_endpoint(self):
        self.write_file("notes.txt", "edited notes\n")
        key = "fixture-copa-key"

        status, output, errors, send = self.run_cli(
            "commit", "--provider", "copa", key=key,
            settings={"AI_PROVIDER": "openai"},
            response_text="TITLE: docs: 메모 수정\nBODY:\n- 메모 내용 갱신",
        )

        self.assertEqual(status, 0, errors)
        self.assertIn("docs: 메모 수정", output)
        self.assertNotIn(key, output + errors)
        send.assert_called_once()
        request = send.call_args.kwargs
        self.assertEqual(request["method"].upper(), "POST")
        self.assertEqual(request["url"], "https://copa.codyssey.kr/v1/chat/completions")
        self.assertEqual(request["headers"]["Authorization"], f"Bearer {key}")
        self.assertFalse(request["allow_redirects"])
        payload = request["json"]
        self.assertEqual(payload["model"], "gpt-5.5")
        self.assertEqual(payload["max_completion_tokens"], 1024)
        self.assertNotIn("temperature", payload)
        self.assertNotIn("store", payload)

    def test_copa_environment_and_model_override_in_dry_run_without_key(self):
        self.write_file("notes.txt", "edited notes\n")
        status, output, errors, send = self.run_cli(
            "pr", "--dry-run", "--model", "course-model", key=None,
            settings={"AI_PROVIDER": "copa", "AI_MODEL": "environment-model"},
        )

        self.assertEqual(status, 0, errors)
        self.assertIn("공급자: copa", output.lower())
        self.assertIn("요청 주소: https://copa.codyssey.kr/v1/chat/completions", output)
        self.assertIn("모델: course-model", output)
        self.assertIn("temperature: 공급자 기본값", output)
        self.assertIn("max_tokens: 2048", output)
        self.assertIn("API 호출: 0회", output)
        send.assert_not_called()

    def test_unknown_provider_is_rejected_without_sending_a_request(self):
        self.write_file("notes.txt", "edited notes\n")
        for arguments, settings in (
            (("--provider", "unknown-provider"), {}),
            ((), {"AI_PROVIDER": "unknown-provider"}),
        ):
            with self.subTest(arguments=arguments, settings=settings):
                status, output, errors, send = self.run_cli("commit", *arguments, settings=settings)

                self.assertEqual(status, 2)
                self.assertFalse(output)
                self.assertIn("provider", errors.lower())
                send.assert_not_called()

    def test_copa_authentication_error_identifies_provider_without_echoing_key(self):
        self.write_file("notes.txt", "edited notes\n")
        key = "fixture-copa-key"
        status, output, errors, send = self.run_cli(
            "commit", "--provider", "copa", key=key,
            http_status=401, response_text=f"Server echoed {key}",
        )

        self.assertEqual(status, 1)
        self.assertFalse(output)
        self.assertIn("401", errors)
        self.assertIn("CoPA", errors)
        self.assertNotIn(key, errors)
        send.assert_called_once()

    def test_safe_mode_redacts_metadata_and_diff_before_request(self):
        secret = "private@example.invalid"
        self.write_file(f"{secret}.txt", f"owner={secret}\n")
        self.write_file("notes.txt", "updated project notes\n")
        self.git("add", ".")

        status, output, errors, send = self.run_cli(
            "commit", "--safe-mode", "--why", f"Confirm the owner at {secret}",
            response_text="TITLE: docs: 메모 변경\nBODY:\n- 프로젝트 메모 갱신",
        )

        self.assertEqual(status, 0, errors)
        send.assert_called_once()
        payload = json.dumps(send.call_args.kwargs["json"], ensure_ascii=False)
        self.assertNotIn(secret, payload)
        self.assertNotIn(secret, output + errors)
        self.assertIn("updated project notes", payload)

    def test_pr_normalizes_sections_and_length_in_a_single_request(self):
        self.git("checkout", "-b", "feature/notes")
        self.write_file("notes.txt", "updated project notes\n")
        self.git("add", "notes.txt")
        self.git("commit", "-m", "update notes")
        self.git("checkout", "main")
        self.write_file("base-only.txt", "main advanced independently\n")
        self.git("add", "base-only.txt")
        self.git("commit", "-m", "advance main")
        self.git("checkout", "feature/notes")
        self.write_file("notes.txt", "uncommitted project notes\n")
        title = "설명" * 50

        status, output, errors, send = self.run_cli(
            "pr", "--base", "main", "--why", "검토에 필요한 예시를 갱신합니다.",
            response_text=f"TITLE: {title}\nBODY:\n### WHY\n- 배경 설명\n**What**\n- 메모 갱신",
        )

        self.assertEqual(status, 0, errors)
        send.assert_called_once()
        request = send.call_args.kwargs["json"]
        context = json.loads(request["messages"][1]["content"])
        self.assertEqual(context["files"], ["notes.txt"])
        self.assertIn("+updated project notes", context["diff"])
        self.assertNotIn("uncommitted project notes", context["diff"])
        self.assertNotIn(title, output)
        title_line = next(line for line in output.splitlines() if line.startswith("설명"))
        self.assertLessEqual(len(title_line), 80)
        for section in ("Why", "What", "How to Test"):
            self.assertRegex(output, rf"(?m)^## {re.escape(section)}\n\s*- \S")
        self.assertIn("- 검토에 필요한 예시를 갱신합니다.", output)
        self.assertNotIn("- 배경 설명", output)
        self.assertIn("- 메모 갱신", output)
        self.assertIn("(확인 필요)", output)
        self.assertIn("[WARN]", output + errors)

    def test_rate_limit_error_leaves_git_untouched_and_hides_response_text(self):
        self.write_file("notes.txt", "edited notes\n")
        before = self.snapshot()
        key = "fixture-api-key"

        status, output, errors, send = self.run_cli(
            "commit", key=key, http_status=429, response_text=f"Server echoed {key}",
        )

        self.assertEqual(status, 1)
        self.assertEqual(before, self.snapshot())
        send.assert_called_once()
        self.assertFalse(output)
        self.assertIn("429", errors)
        self.assertNotIn(key, errors)

    def test_truncated_pr_reports_the_token_limit_and_fills_missing_sections(self):
        self.write_file("notes.txt", "edited notes\n")

        status, output, errors, send = self.run_cli(
            "pr", "--max-tokens", "12", finish_reason="length",
            response_text="TITLE: 메모 수정\nBODY:\n## What\n- 메모 수정",
        )

        self.assertEqual(status, 0, errors)
        send.assert_called_once()
        self.assertIn("응답이 잘렸습니다", errors)
        self.assertIn("--max-tokens", errors)
        self.assertIn("## How to Test\n- (확인 필요)", output)


if __name__ == "__main__":
    unittest.main()
