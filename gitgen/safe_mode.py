"""Mask known secrets and limit the Git context sent to the model."""

from __future__ import annotations

import re
from dataclasses import dataclass


MAX_FILES = 10
MAX_LINES = 200
MAX_LINES_PER_FILE = 60
MAX_DIFF_BYTES = 24 * 1024
MAX_METADATA_BYTES = 1024

SENSITIVE_NAMES = {
    ".envrc", ".git-credentials", ".gnupg", ".netrc", ".npmrc", ".pypirc",
    ".ssh", ".aws",
    "credentials", "credentials.json", "secrets", "secrets.json",
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519",
    "bun.lockb", "package-lock.json", "npm-shrinkwrap.json",
    "pnpm-lock.yaml", "shrinkwrap.yaml",
}
SENSITIVE_EXTENSIONS = (".lock", ".pem", ".key", ".p12", ".pfx")
DIFF_HEADER = re.compile(r"^diff --git (.*)$", re.MULTILINE)
QUOTED_PATH = re.compile(r'"(?:[^"\\]|\\.)*"')
GIT_ESCAPE = re.compile(r"\\([0-7]{3}|.)")
GIT_ESCAPE_BYTES = {
    "a": b"\a", "b": b"\b", "t": b"\t", "n": b"\n",
    "v": b"\v", "f": b"\f", "r": b"\r", '"': b'"', "\\": b"\\",
}

MASK_RULES = (
    (
        "PRIVATE_KEY",
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?"
            r"(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)",
            re.DOTALL,
        ),
    ),
    ("ASSIGNMENT", re.compile(
        r"""(?ix)
        (?P<label>(?<![a-z0-9])(?:[a-z0-9][a-z0-9_-]{0,63}[_-])?
        (?:api[_-]?key|password|passwd|secret(?:[_-]?key)?|token|
           private[_-]?key|access[_-]?key|credentials?)
        ["']?[ \t]*[:=][ \t]*)
        (?:"(?:\\[^\r\n]|[^"\\\r\n])+"|'(?:\\[^\r\n]|[^'\\\r\n])+'|
           [^\s"'#,;\]}]+)
        """
    )),
    ("AUTH_TOKEN", re.compile(
        r"(?i)(?P<label>\bBearer\s+)[A-Za-z0-9._~/+=-]{8,}"
    )),
    ("URL_CREDENTIALS", re.compile(
        r"(?P<label>\b[a-zA-Z][a-zA-Z0-9+.-]*://)"
        r"[^\s/:@]+:[^\s/@]+(?=@)"
    )),
    ("API_KEY", re.compile(
        r"(?<![A-Za-z0-9])(?:sk-[A-Za-z0-9_-]{12,}|"
        r"(?:AKIA|ASIA)[A-Z0-9]{16}|AIza[A-Za-z0-9_-]{35}|"
        r"gh[pousr]_[A-Za-z0-9_]{16,}|github_pat_[A-Za-z0-9_]{20,})"
    )),
    ("EMAIL", re.compile(r"(?<![\w.%+-])[\w.%+-]+@[\w.-]+\.[A-Za-z]{2,}")),
    ("PHONE", re.compile(r"(?<!\d)(?:\+82[ -]?10|010)[ -]?\d{4}[ -]?\d{4}(?!\d)")),
    ("PERSONAL_ID", re.compile(r"(?<!\d)\d{6}-[1-8]\d{6}(?!\d)")),
)


@dataclass(frozen=True)
class SafeContext:
    branch: str
    files: tuple[str, ...]
    diff: str
    why: str | None
    masked_count: int = 0
    excluded_count: int = 0
    omitted_lines: int = 0
    notes: tuple[str, ...] = ()


def _mask(text: str) -> tuple[str, int]:
    total = 0
    for label, pattern in MASK_RULES:
        def replace(match: re.Match[str]) -> str:
            prefix = match.groupdict().get("label", "")
            return f"{prefix}[MASKED:{label}]"

        text, matches = pattern.subn(replace, text)
        total += matches
    return text, total


def _metadata(text: str) -> tuple[str, int, bool]:
    masked, count = _mask(text)
    encoded = masked.encode("utf-8", errors="replace")
    if len(encoded) <= MAX_METADATA_BYTES:
        return masked, count, False
    suffix = "…"
    limit = MAX_METADATA_BYTES - len(suffix.encode("utf-8"))
    return encoded[:limit].decode("utf-8", errors="ignore") + suffix, count, True


def _git_path(value: str, prefix: str) -> str | None:
    if value.startswith('"'):
        if not QUOTED_PATH.fullmatch(value):
            return None
        body = value[1:-1]
        parts: list[bytes] = []
        end = 0
        for match in GIT_ESCAPE.finditer(body):
            parts.append(body[end:match.start()].encode("utf-8"))
            escape = match[1]
            if len(escape) == 3:
                if int(escape, 8) > 255:
                    return None
                parts.append(bytes([int(escape, 8)]))
            elif escape in GIT_ESCAPE_BYTES:
                parts.append(GIT_ESCAPE_BYTES[escape])
            else:
                return None
            end = match.end()
        parts.append(body[end:].encode("utf-8"))
        value = b"".join(parts).decode("utf-8", errors="replace")
    if value.startswith(prefix):
        return value[len(prefix):]
    return None


def _patch_paths(header: str, names: set[str]) -> tuple[str, str] | None:
    # Git quotes tabs and quotes in filenames, but leaves spaces unquoted.
    # Resolve ambiguous separators against the collected --name-status -z paths.
    candidates = set()
    for boundary in re.finditer(r' (?="?b/)', header):
        old = _git_path(header[:boundary.start()], "a/")
        new = _git_path(header[boundary.end():], "b/")
        if old in names and new in names:
            candidates.add((old, new))
    if len(candidates) == 1:
        return candidates.pop()
    return None


def _sensitive_path(path: str) -> bool:
    return any(
        name in SENSITIVE_NAMES
        or name == ".env"
        or name.startswith((".env.", ".env-", ".env_"))
        or name.endswith(SENSITIVE_EXTENSIONS)
        for name in re.split(r"[/\\]", path.casefold())
    )


def _binary_patch(patch: str) -> bool:
    if "\0" in patch:
        return True
    for line in patch.split("\n"):
        if line.startswith("@@"):
            break
        if line == "GIT binary patch" or line.startswith("Binary files "):
            return True
    return False


def prepare_context(
    branch: str, files: tuple[str, ...], diff: str, why: str | None, *, enabled: bool
) -> SafeContext:
    """Return the entire context that may be included in the API request."""
    if not enabled:
        return SafeContext(branch, files, diff, why)

    branch, masked_count, clipped_branch = _metadata(branch)
    clipped_why = False
    if why is not None:
        why, count, clipped_why = _metadata(why)
        masked_count += count

    headers = tuple(DIFF_HEADER.finditer(diff))
    names = set(files)
    selected_files: set[str] = set()
    selected_lines: list[str] = []
    used_bytes = 0
    kept_blocks = excluded_count = omitted_lines = unknown_blocks = 0
    for index, header in enumerate(headers):
        if kept_blocks == MAX_FILES or len(selected_lines) == MAX_LINES:
            excluded_count += len(headers) - index
            break

        end = headers[index + 1].start() if index + 1 < len(headers) else len(diff)
        patch = diff[header.start():end].removesuffix("\n")
        paths = _patch_paths(header[1], names)
        if paths is None:
            unknown_blocks += 1
            excluded_count += 1
            continue
        if any(map(_sensitive_path, paths)) or _binary_patch(patch):
            excluded_count += 1
            continue

        masked_patch, count = _mask(patch)
        lines = masked_patch.split("\n")
        room = min(MAX_LINES_PER_FILE, MAX_LINES - len(selected_lines))
        taken: list[str] = []
        for line in lines[:room]:
            size = len(line.encode("utf-8", errors="replace")) + 1
            if used_bytes + size > MAX_DIFF_BYTES:
                if not taken:
                    break
                continue
            taken.append(line)
            used_bytes += size

        if not taken:
            excluded_count += 1
            continue
        kept_blocks += 1
        masked_count += count
        omitted_lines += len(lines) - len(taken)
        selected_files.update(paths)
        selected_lines.extend(taken)

    notes: list[str] = []
    if diff and (not headers or headers[0].start() != 0 or unknown_blocks):
        notes.append("파일 경로를 확인할 수 없는 diff를 제외했습니다.")
    if clipped_branch or clipped_why:
        notes.append("브랜치 이름 또는 변경 이유의 전송 길이를 제한했습니다.")
    sanitized_files = []
    clipped_file = False
    for path in dict.fromkeys(files):
        if path in selected_files:
            path, count, clipped = _metadata(path)
            sanitized_files.append(path)
            masked_count += count
            clipped_file = clipped_file or clipped
    if clipped_file:
        notes.append("파일 이름의 전송 길이를 제한했습니다.")

    return SafeContext(
        branch=branch,
        files=tuple(sanitized_files),
        diff="\n".join(selected_lines),
        why=why,
        masked_count=masked_count,
        excluded_count=excluded_count,
        omitted_lines=omitted_lines,
        notes=tuple(notes),
    )
