"""模型驱动阶段的编排：JD 分析、匹配、草稿、语义核查、笔记提取。"""

from __future__ import annotations

from typing import Any

from .prompts import (
    analyze_jd_prompt,
    draft_resume_prompt,
    extract_project_prompt,
    match_projects_prompt,
    semantic_audit_prompt,
    validate_semantic_verdicts,
)
from .schema import (
    validate_draft,
    validate_extracted_project,
    validate_jd_analysis,
    validate_match,
)


def analyze_jd(llm: Any, jd_text: str) -> dict[str, Any]:
    system, user = analyze_jd_prompt(jd_text)
    return llm.chat_json(system, user, validator=validate_jd_analysis, purpose="fast")


def match_projects(
    llm: Any,
    analysis: dict[str, Any],
    me: dict[str, Any],
    projects: list[dict[str, Any]],
) -> dict[str, Any]:
    system, user = match_projects_prompt(analysis, me, projects)
    return llm.chat_json(
        system,
        user,
        validator=lambda data: validate_match(data, analysis, projects),
        purpose="fast",
    )


def draft_resume(
    llm: Any,
    *,
    me: dict[str, Any],
    projects: list[dict[str, Any]],
    analysis: dict[str, Any],
    match: dict[str, Any],
    pages: int,
) -> dict[str, Any]:
    system, user = draft_resume_prompt(me=me, projects=projects, analysis=analysis, match=match, pages=pages)
    return llm.chat_json(
        system,
        user,
        validator=lambda data: validate_draft(data, me=me, projects=projects, pages=pages),
        purpose="default",
    )


def semantic_audit(llm: Any, items: list[dict[str, Any]]) -> list[dict[str, str]]:
    """返回 [{id, verdict, reason}]，只包含模型实际返回的条目。"""
    if not items:
        return []
    system, user = semantic_audit_prompt(items)
    item_ids = [item["id"] for item in items]
    data = llm.chat_json(
        system,
        user,
        validator=lambda raw: validate_semantic_verdicts(raw, item_ids),
        purpose="fast",
    )
    return data["verdicts"]


def extract_project_card(
    llm: Any,
    *,
    notes: str,
    me: dict[str, Any],
    projects: list[dict[str, Any]],
) -> dict[str, Any]:
    system, user = extract_project_prompt(notes, me, projects)
    return llm.chat_json(
        system,
        user,
        validator=lambda data: validate_extracted_project(data, me=me, projects=projects),
        purpose="default",
    )
