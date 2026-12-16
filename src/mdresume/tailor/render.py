"""把个人资料 + 草稿渲染成 mdresume 约定格式的 Markdown，以及匹配报告。"""

from __future__ import annotations

from typing import Any

from .schema import (
    PRIORITY_LABELS,
    STRENGTH_LABELS,
    format_period,
    project_period,
    sorted_experiences,
)


def _one_line(text: Any) -> str:
    return " ".join(str(text or "").split())


def _contact_line(contacts: list[Any]) -> str:
    parts: list[str] = []
    for item in contacts:
        if isinstance(item, str):
            if item.strip():
                parts.append(_one_line(item))
        elif isinstance(item, dict) and item.get("text") and item.get("url"):
            parts.append(f"[{_one_line(item['text'])}]({item['url']})")
    return " · ".join(parts)


def _experience_heading(exp: dict[str, Any]) -> str:
    company = _one_line(exp.get("company", ""))
    if exp.get("unit"):
        company += " · " + _one_line(exp["unit"])
    parts = [company]
    if exp.get("location"):
        parts.append(_one_line(exp["location"]))
    if exp.get("role"):
        parts.append(_one_line(exp["role"]))
    parts.append(format_period(exp.get("period")))
    return "｜".join(parts)


def _education_heading(item: dict[str, Any]) -> str:
    school = _one_line(item.get("school", ""))
    if item.get("location"):
        school += " · " + _one_line(item["location"])
    return "｜".join([school, _one_line(item.get("degree", "")), _one_line(item.get("period", ""))])


def _project_heading(project: dict[str, Any], period: dict[str, str] | None) -> str:
    title = _one_line(project.get("name", ""))
    links = []
    for link in project.get("links", []):
        links.append(f"[{_one_line(link.get('label', '链接'))}]({link['url']})")
    if links:
        title += " · " + " ".join(links)
    period_text = format_period(period)
    if not period_text:
        return title
    # mdresume 的 h3 约定：至少三段（用全角｜分隔）且最后一段是日期时才会把日期右对齐
    kind_label = "个人项目" if project.get("kind") == "personal" else "学术项目"
    return f"{title}｜{kind_label}｜{period_text}"


def render_resume_markdown(
    me: dict[str, Any],
    projects: list[dict[str, Any]],
    draft: dict[str, Any],
) -> str:
    """生成符合 mdresume 写法约定的 Markdown 简历。"""
    project_map = {p["id"]: p for p in projects}
    exp_map = {e["id"]: e for e in me.get("experiences", [])}
    exp_order = [e["id"] for e in sorted_experiences(me.get("experiences", []))]

    # 按 bullet 首次出现的顺序收集项目和经历，同时保持模型给出的优先级顺序。
    bullets_by_project: dict[str, list[dict[str, Any]]] = {}
    for bullet in draft.get("bullets", []):
        bullets_by_project.setdefault(bullet["project_id"], []).append(bullet)
    work_selected = [pid for pid in bullets_by_project if project_map.get(pid, {}).get("kind") == "work"]
    other_selected = [pid for pid in bullets_by_project if project_map.get(pid, {}).get("kind") != "work"]
    bullets_by_exp: dict[str, list[dict[str, Any]]] = {eid: [] for eid in exp_order}
    # 同一段经历下保持模型给出的要点顺序（不同项目可以交错）
    for bullet in draft.get("bullets", []):
        project = project_map.get(bullet["project_id"], {})
        exp_id = project.get("experience")
        if project.get("kind") == "work" and exp_id in bullets_by_exp:
            bullets_by_exp[exp_id].append(bullet)

    intro_map = {item["experience_id"]: item["text"] for item in draft.get("experience_intros", []) if item.get("text")}
    basics = me.get("basics", {})
    name = _one_line(basics.get("name")) or "简历"
    subtitle = _one_line(basics.get("subtitle")) or _one_line(draft.get("headline", ""))
    contacts = _contact_line(basics.get("contacts", []))

    lines: list[str] = [f"# {name}", ""]
    if subtitle:
        lines.extend([subtitle, ""])
    if contacts:
        lines.extend([contacts, ""])
    lines.extend(["---", ""])

    def add_section(title: str) -> None:
        lines.extend([f"## {title}", ""])

    def add_paragraph(text: str) -> None:
        text = _one_line(text)
        if text:
            lines.extend([text, ""])

    def add_bullets(texts: list[str]) -> None:
        clean = [_one_line(t) for t in texts if _one_line(t)]
        if clean:
            lines.extend(f"- {text}" for text in clean)
            lines.append("")

    # 个人优势
    headline = _one_line(draft.get("headline"))
    summary = draft.get("summary", [])
    if summary or headline:
        add_section("个人优势")
        if headline:
            add_paragraph(f"**{headline}**")
        add_bullets(summary)

    # 工作经历
    if exp_order:
        add_section("工作经历")
        for exp_id in exp_order:
            exp = exp_map[exp_id]
            lines.extend([f"### {_experience_heading(exp)}", ""])
            bullets = [b["text"] for b in bullets_by_exp.get(exp_id, [])]
            intro = intro_map.get(exp_id, "")
            if intro:
                add_paragraph(intro)
            elif not bullets and exp.get("overview"):
                add_paragraph(exp["overview"][0])
            add_bullets(bullets)

    # 非工作项目（个人 / 学术）
    if other_selected:
        add_section("项目经历")
        for pid in other_selected:
            project = project_map[pid]
            period = project_period(project, exp_map)
            lines.extend([f"### {_project_heading(project, period)}", ""])
            add_bullets([b["text"] for b in bullets_by_project[pid]])

    # 个人技能
    if draft.get("skills"):
        add_section("个人技能")
        skill_lines: list[str] = []
        for group in draft["skills"]:
            items = "；".join(_one_line(item) for item in group.get("items", []) if _one_line(item))
            if items:
                skill_lines.append(f"- **{_one_line(group.get('group'))}**：{items}")
        if skill_lines:
            lines.extend(skill_lines)
            lines.append("")

    # 教育背景
    if me.get("education"):
        add_section("教育背景")
        for item in me["education"]:
            lines.extend([f"### {_education_heading(item)}", ""])

    # 荣誉奖项
    if me.get("honors"):
        add_section("荣誉奖项")
        add_bullets(me["honors"])

    # 去掉末尾多余空行，保留单个换行
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines) + "\n"


def _cell(text: Any) -> str:
    return _one_line(text).replace("|", "\\|")


def render_match_markdown(
    analysis: dict[str, Any],
    match: dict[str, Any],
    projects: list[dict[str, Any]],
) -> str:
    project_map = {p["id"]: p for p in projects}
    title = analysis.get("role_title") or "未命名岗位"
    if analysis.get("company"):
        title += f" @ {analysis['company']}"
    lines: list[str] = [f"# JD 匹配报告：{title}", ""]
    if analysis.get("summary"):
        lines.extend([_one_line(analysis["summary"]), ""])

    req_map = {r["id"]: r for r in analysis.get("requirements", [])}
    lines.extend(
        [
            "## 需求拆解与匹配",
            "",
            "| 编号 | 优先级 | 要求 | 匹配项目 | 匹配程度 | 说明 |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
    )
    for m in match.get("matches", []):
        req = req_map.get(m["requirement_id"], {})
        project_names = "、".join(project_map[pid]["name"] for pid in m.get("project_ids", []) if pid in project_map) or "—"
        lines.append(
            "| {id} | {priority} | {req} | {projects} | {strength} | {reason} |".format(
                id=_cell(m["requirement_id"]),
                priority=_cell(PRIORITY_LABELS.get(req.get("priority", ""), req.get("priority", ""))),
                req=_cell(req.get("text", "")),
                projects=_cell(project_names),
                strength=_cell(STRENGTH_LABELS.get(m.get("strength", ""), m.get("strength", ""))),
                reason=_cell(m.get("reason", "")),
            )
        )
    lines.append("")

    ranking = match.get("project_ranking", [])
    if ranking:
        lines.extend(["## 项目相关度", ""])
        for index, row in enumerate(ranking, 1):
            pid = row.get("project_id", "")
            name = project_map.get(pid, {}).get("name", pid)
            reason = _one_line(row.get("reason", ""))
            score = row.get("score", 0)
            suffix = f"：{reason}" if reason else ""
            lines.append(f"{index}. **{name}**（`{pid}`）— {score} 分{suffix}")
        lines.append("")

    lines.extend(["## 缺口", ""])
    gaps = match.get("gaps", [])
    if gaps:
        for gap in gaps:
            lines.append(f"- **{gap['requirement_id']}** {_one_line(gap['text'])}：{_one_line(gap.get('advice', ''))}")
    else:
        lines.append("未发现明显缺口。")
    lines.append("")

    # 证据出处单独列在末尾，便于人工核对
    reqs_with_evidence = [r for r in analysis.get("requirements", []) if r.get("evidence")]
    if reqs_with_evidence:
        lines.extend(["## JD 原文依据", ""])
        for req in reqs_with_evidence:
            lines.append(f"- **{req['id']}**：{_one_line(req['evidence'])}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"
