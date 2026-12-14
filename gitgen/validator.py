from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class Draft:
    title: str
    body: str = ""
    warnings: tuple[str, ...] = ()


SECTIONS = ("Why", "What", "How to Test")
SECTION_PLACEHOLDERS = {
    "Why": "(확인 필요) 변경 배경을 작성하세요.",
    "What": "(확인 필요) 변경 사항을 확인하고 작성하세요.",
    "How to Test": "(확인 필요) 검증 방법을 작성하세요.",
}
SECTION_HEADER = re.compile(
    r"(?P<name>why|what|how\s+to\s+test)(?:\s*\([^)]*\))?\s*(?::\s*(?P<item>.*))?",
    re.IGNORECASE,
)
TITLE_LABEL = re.compile(r"^TITLE\s*:\s*", re.IGNORECASE)
BODY_LABEL = re.compile(r"^BODY\s*:\s*", re.IGNORECASE)
BULLET = re.compile(r"^(?:[-*+]|\d+[.)])(?:\s+|$)")
COMMIT_TITLE = re.compile(
    r"(?P<type>feat|fix|docs|refactor|test|chore|style|perf|build|ci|revert)"
    r"(?:\((?P<scope>[^()\s:]+)\))?(?P<breaking>!)?\s*:\s*(?P<summary>.+)",
    re.IGNORECASE,
)
TERMINAL_ESCAPE = re.compile(
    r"(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]|"
    r"(?:\x1b\]|\x9d)[^\x07\x1b\x9c]*(?:\x07|\x1b\\|\x9c)|"
    r"\x1b[ -/]*[@-~]"
)


def _clean_text(value: str) -> str:
    value = TERMINAL_ESCAPE.sub("", value).replace("\r\n", "\n").replace("\r", "\n")
    value = value.replace("\t", " ").replace("\u2028", " ").replace("\u2029", " ")
    return "".join(
        char
        for char in value
        if char == "\n" or unicodedata.category(char) not in {"Cc", "Cf", "Cs"}
    )


def _section_header(line: str) -> tuple[str, str] | None:
    line = re.sub(r"^#{1,6}\s+", "", line).rstrip("# ").replace("**", "").strip()
    match = SECTION_HEADER.fullmatch(line)
    if match is None:
        return None
    key = " ".join(match["name"].lower().split())
    name = next(section for section in SECTIONS if section.lower() == key)
    return name, match["item"] or ""


def _parse_reply(text: str) -> tuple[str, list[str]]:
    lines = [line.strip() for line in _clean_text(text).split("\n")]
    lines = [line for line in lines if line and not line.startswith(("```", "~~~"))]
    for index, line in enumerate(lines):
        if BODY_LABEL.match(line) or _section_header(line):
            break
        if TITLE_LABEL.match(line):
            return TITLE_LABEL.sub("", line, count=1), lines[index + 1 :]

    if lines and not (BODY_LABEL.match(lines[0]) or _section_header(lines[0])):
        return lines[0], lines[1:]
    return "", lines


def _shorten(value: str, limit: int) -> str:
    head = value[: limit - 1].rstrip()
    if len(value) > len(head) and not value[len(head)].isspace():
        boundary = head.rfind(" ")
        if boundary >= (limit - 1) * 0.75:
            head = head[:boundary]
    return head + "…"


def _valid_title(mode: str, title: str, warnings: list[str]) -> str:
    title = re.sub(r"^#{1,6}\s+", "", title)
    title = " ".join(title.split()).rstrip(".。")
    for marker in ("**", "`", "*"):
        if title.startswith(marker) and title.endswith(marker):
            title = title[len(marker) : -len(marker)].strip().rstrip(".。")
            break
    if not any(char.isalnum() for char in title):
        title = "(확인 필요) 변경 사항 요약"
        warnings.append("AI 응답의 제목을 확인할 수 없어 작성 표시를 추가했습니다.")
        return f"chore: {title}" if mode == "commit" else title

    if mode == "pr":
        if len(title) > 80:
            warnings.append("PR 제목을 80자 이내로 줄였습니다. 제목을 검토하세요.")
            return _shorten(title, 80)
        return title

    match = COMMIT_TITLE.fullmatch(title)
    if match:
        prefix = match["type"].lower()
        if match["scope"]:
            scope = f"({match['scope']})"
            if len(scope) <= 50:
                prefix += scope
            else:
                warnings.append("커밋 제목의 scope가 길어 생략했습니다. scope를 검토하세요.")
        prefix += match["breaking"] or ""
        summary = match["summary"].strip()
    else:
        prefix, summary = "chore", title
        warnings.append("커밋 제목에 기본 유형 chore를 붙였습니다. 유형을 검토하세요.")

    title = f"{prefix}: {summary}"
    if len(title) > 72:
        warnings.append("커밋 제목을 72자 이내로 줄였습니다. 제목을 검토하세요.")
        return f"{prefix}: {_shorten(summary, 70 - len(prefix))}"
    if len(title) > 50:
        warnings.append("커밋 제목이 권장 길이 50자를 넘습니다.")
    return title


def _body_item(line: str) -> str:
    line = BODY_LABEL.sub("", line, count=1)
    return BULLET.sub("", line, count=1).strip()


def _commit_body(lines: list[str], warnings: list[str]) -> str:
    items = [item for line in lines if (item := _body_item(line))]
    if len(items) > 2:
        warnings.append("커밋 본문을 처음 두 개의 불릿으로 줄였습니다.")
    return "\n".join(f"- {item}" for item in items[:2])


def _pr_body(lines: list[str], why: str | None, warnings: list[str]) -> str:
    sections: dict[str, list[str]] = {name: [] for name in SECTIONS}
    current = None
    for line in lines:
        heading = _section_header(line)
        if heading:
            current, line = heading
        elif re.match(r"^#{1,6}\s+", line):
            current = None
        if current and (item := _body_item(line)):
            sections[current].append(item)

    reason = " ".join(_clean_text(why or "").split())
    sections["Why"] = [reason] if reason else []
    for name, items in sections.items():
        if not items:
            items.append(SECTION_PLACEHOLDERS[name])
            if name == "Why":
                warnings.append("변경 배경을 입력하려면 --why를 사용하세요.")
            else:
                warnings.append(f"{name} 섹션이 비어 있어 작성 표시를 추가했습니다.")
        elif name == "How to Test":
            warnings.append("How to Test에 제안된 검증 절차를 실행 전 검토하세요.")

    blocks = [
        f"## {name}\n" + "\n".join(f"- {item}" for item in sections[name])
        for name in SECTIONS
    ]
    return "\n\n".join(blocks)


def validate_draft(mode: str, text: str, why: str | None) -> Draft:
    raw_title, lines = _parse_reply(text)
    warnings: list[str] = []
    title = _valid_title(mode, raw_title, warnings)
    body = _commit_body(lines, warnings) if mode == "commit" else _pr_body(lines, why, warnings)
    return Draft(title, body, tuple(warnings))
