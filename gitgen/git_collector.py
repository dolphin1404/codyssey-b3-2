"""Collect a patch and its paths without changing the Git index or history."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import subprocess


class GitError(RuntimeError):
    """Git cannot provide a usable view of the requested changes."""


@dataclass(frozen=True)
class GitChanges:
    root: Path
    branch: str
    files: tuple[str, ...]
    diff: str
    untracked_count: int
    source: str
    notices: tuple[str, ...] = ()


_CONFLICTS = {"DD", "AU", "UD", "UA", "DU", "AA", "UU"}
_DEFAULT_BASES = (
    ("origin/HEAD", "refs/remotes/origin/HEAD"),
    ("main", "refs/heads/main"),
    ("origin/main", "refs/remotes/origin/main"),
    ("master", "refs/heads/master"),
    ("origin/master", "refs/remotes/origin/master"),
)


def _git(
    *args: str,
    root: Path | None = None,
    error: str = "Git 변경 사항을 읽지 못했습니다. git status 결과를 확인하세요.",
    allow_missing: bool = False,
) -> str:
    try:
        result = subprocess.run(
            [
                "git", "--no-pager", "-c", "core.quotePath=false", "-c",
                "core.fsmonitor=false", "-c", "color.ui=false", *args,
            ],
            cwd=root,
            env={
                **os.environ,
                "GIT_OPTIONAL_LOCKS": "0",
                "GIT_NO_LAZY_FETCH": "1",
                "LC_ALL": "C",
            },
            input=b"",
            capture_output=True,
            timeout=30,
            check=False,
        )
    except FileNotFoundError as exc:
        raise GitError("git 명령을 찾을 수 없습니다. Git 설치 여부를 확인하세요.") from exc
    except subprocess.TimeoutExpired as exc:
        raise GitError("Git 명령의 실행 시간이 초과되었습니다.") from exc
    except OSError as exc:
        raise GitError("Git 명령을 실행할 수 없습니다.") from exc
    if allow_missing and result.returncode == 1:
        return ""
    if result.returncode:
        raise GitError(error)
    return result.stdout.decode("utf-8", errors="replace")


def _commit_id(root: Path, ref: str) -> str:
    return _git(
        "rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}",
        root=root, allow_missing=True,
    ).strip()


def _read_patch(root: Path, *revisions: str) -> tuple[tuple[str, ...], str]:
    output = _git(
        "diff", "--patch-with-raw", "-z", "--no-relative", "--no-color",
        "--no-ext-diff", "--no-textconv", "--find-renames",
        "--src-prefix=a/", "--dst-prefix=b/", "--submodule=short",
        "--ignore-submodules=none", *revisions, "--", root=root,
    )
    if not output:
        return (), ""

    # The double NUL separates raw path records from the patch in one invocation.
    raw, separator, patch = output.partition("\0\0")
    if not separator or not patch:
        raise GitError("Git diff의 파일 목록과 변경 내용을 읽지 못했습니다.")
    records = iter(raw.split("\0"))
    files = []
    try:
        for header in records:
            status = header.split()[-1]
            files.append(next(records))
            if status.startswith(("R", "C")):
                files.append(next(records))
    except (IndexError, StopIteration) as exc:
        raise GitError("Git diff의 파일 목록을 읽지 못했습니다.") from exc
    return tuple(dict.fromkeys(files)), patch


def _pr_base(root: Path, head: str, base: str | None) -> tuple[str, str] | None:
    candidates = ((base, base),) if base is not None else _DEFAULT_BASES
    for label, ref in candidates:
        base_commit = _commit_id(root, ref)
        if not base_commit:
            if base is not None:
                raise GitError("--base로 지정한 기준을 찾을 수 없습니다. 로컬 브랜치나 ref를 확인하세요.")
            continue
        if not head:
            return None
        ancestor = _git("merge-base", base_commit, head, root=root, allow_missing=True).strip()
        if ancestor:
            return label, ancestor
        if base is not None:
            raise GitError("--base 기준과 현재 브랜치에 공통 커밋이 없습니다. 기준 브랜치를 확인하세요.")
    return None


def collect_changes(mode: str, base: str | None = None) -> GitChanges:
    root_path = _git(
        "rev-parse", "--show-toplevel",
        error="Git 작업 트리 안에서 실행하세요. 먼저 git status가 동작하는지 확인하세요.",
    ).removesuffix("\n")
    root = Path(root_path.removesuffix("\r") if os.name == "nt" else root_path)
    status = _git(
        "status", "--porcelain=v1", "-z", "--branch", "--no-renames",
        "--untracked-files=all", "--ignore-submodules=none", root=root,
    )
    branch_record, *entries = status.rstrip("\0").split("\0")
    branch = branch_record.removeprefix("## ").split("...", 1)[0]
    branch = branch.removeprefix("No commits yet on ").removeprefix("Initial commit on ")
    untracked_count = sum(entry.startswith("?? ") for entry in entries)
    tracked_statuses = [entry[:2] for entry in entries if not entry.startswith("?? ")]
    if _CONFLICTS.intersection(tracked_statuses):
        raise GitError("병합 충돌이 있습니다. git status를 확인하고 충돌을 해결하세요.")

    if mode == "commit":
        files, diff = _read_patch(root, "--cached")
        if diff:
            notices = ()
            if any(code[1] != " " for code in tracked_statuses):
                notices = ("스테이징하지 않은 변경을 커밋 초안에서 제외했습니다.",)
            return GitChanges(root, branch, files, diff, untracked_count, "git diff --cached", notices)
        files, diff = _read_patch(root)
        return GitChanges(root, branch, files, diff, untracked_count, "git diff")

    head = _commit_id(root, "HEAD")
    basis = _pr_base(root, head, base)
    if basis is not None:
        label, ancestor = basis
        files, diff = _read_patch(root, ancestor, head)
        if diff:
            notices = ("커밋되지 않은 변경을 PR 초안에서 제외했습니다.",) if tracked_statuses else ()
            return GitChanges(root, branch, files, diff, untracked_count, f"git diff {label}...HEAD", notices)

    if head:
        files, diff = _read_patch(root, head)
    else:
        empty_tree = _git("hash-object", "-t", "tree", "--stdin", root=root).strip()
        files, diff = _read_patch(root, empty_tree)
    return GitChanges(root, branch, files, diff, untracked_count, "로컬 추적 파일 변경")
