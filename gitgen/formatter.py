from .validator import Draft


def format_draft(mode: str, draft: Draft) -> str:
    if mode == "commit":
        heading = "──────── 커밋 메시지 초안 ────────"
        message = "\n\n".join(part for part in (draft.title, draft.body) if part)
        return f"{heading}\n{message}"

    return (
        f"──────── PR 제목 초안 ────────\n{draft.title}\n\n"
        f"──────── PR 본문 초안 ────────\n{draft.body}"
    )
