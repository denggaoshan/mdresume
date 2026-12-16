"""生成简历的自动审计：本地确定性校验 + 模型语义核查。

本地校验负责硬事实：来源引用、数字、技术词、贡献级别、技能来源。
语义核查负责本地规则难以覆盖的部分：范围扩大、因果夸大、把参与写成负责等。
"""

from __future__ import annotations

import re
from typing import Any

from .schema import (
    OWNERSHIP_LABELS,
    OWNERSHIP_STRENGTH,
    effective_ownership,
    experience_refs,
    fact_refs,
    metric_text,
    source_ref_label,
)

_COMPOUND_UNITS = (
    "万核",
    "千卡",
    "百卡",
    "个月",
    "分钟",
    "小时",
    "GB",
    "TB",
    "PB",
    "MB",
    "ms",
    "%",
    "％",
    "‰",
    "万",
    "亿",
    "千",
    "百",
    "k",
    "K",
    "M",
    "B",
    "s",
    "天",
    "周",
    "年",
    "人",
    "核",
    "卡",
    "倍",
    "次",
    "台",
    "个",
)
_UNIT_RE = "|".join(re.escape(unit) for unit in sorted(_COMPOUND_UNITS, key=len, reverse=True))
_QUANTITY_RE = re.compile(r"(?<![A-Za-z0-9-])(\d+(?:,\d{3})*(?:\.\d+)?)(?:\s*(" + _UNIT_RE + r"))?(\+?)")
_TECH_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z][A-Za-z0-9]*(?:[+#]{1,2}|\.(?:js|NET))?)(?![A-Za-z0-9])")
_LATIN_STOP = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in", "is", "of", "on", "or", "the", "to", "via", "with",
}
_LEAD_WORDS_RE = re.compile(r"主导|牵头|带领|带队|主持|从\s*0\s*到\s*1")
_OWN_WORDS_RE = re.compile(r"负责|独立完成|独立设计|独立落地|独自负责")

VERDICT_LABELS = {"supported": "有依据", "partial": "部分有依据", "unsupported": "无依据"}
TYPE_LABELS = {"headline": "定位", "summary": "个人优势", "intro": "经历概述", "bullet": "要点"}


def extract_quantities(text: str) -> set[str]:
    """提取文本中的“数字+单位”规范形式，用于核对数字是否被篡改或新增。"""
    found: set[str] = set()
    for match in _QUANTITY_RE.finditer(text or ""):
        number = match.group(1).replace(",", "")
        unit = (match.group(2) or "").lower()
        plus = match.group(3) or ""
        found.add(f"{number}{unit}{plus}")
    return found


def extract_tech_tokens(text: str) -> set[str]:
    """提取文本中的英文/技术词（不含 P0、K8s 这类以字母开头的数字尾缀之外的普通数字）。"""
    tokens: set[str] = set()
    for match in _TECH_TOKEN_RE.finditer(text or ""):
        token = match.group(1)
        if len(token) < 2 or token.lower() in _LATIN_STOP:
            continue
        tokens.add(token.lower())
    return tokens


def _profile_token_set(me: dict[str, Any], projects: list[dict[str, Any]]) -> set[str]:
    chunks: list[str] = []
    chunks.extend(me.get("honors", []))
    for group in me.get("skills", []):
        chunks.append(group.get("group", ""))
        chunks.extend(group.get("items", []))
    for exp in me.get("experiences", []):
        chunks.extend(exp.get("overview", []))
        chunks.extend(metric_text(m) for m in exp.get("metrics", []))
    for project in projects:
        chunks.extend(fact_refs(project).values())
        chunks.extend(project.get("tech", []))
        chunks.extend(project.get("themes", []))
        chunks.extend(link.get("label", "") for link in project.get("links", []))
    return extract_tech_tokens("\n".join(chunks))


def _ownership_violation(text: str, max_strength: int, source_text: str) -> str | None:
    """若文本用了高于贡献级别的措辞，且来源原文里也没有对应词，则返回违规词。"""
    source = source_text or ""
    lead_match = _LEAD_WORDS_RE.search(text)
    if lead_match and max_strength < OWNERSHIP_STRENGTH["led"]:
        word = re.sub(r"\s+", "", lead_match.group(0))
        if word not in re.sub(r"\s+", "", source):
            return lead_match.group(0)
    own_match = _OWN_WORDS_RE.search(text)
    if own_match and max_strength < OWNERSHIP_STRENGTH["owned"]:
        word = own_match.group(0)
        if word not in source:
            return word
    return None


def _make_issue(severity: str, code: str, message: str, item_id: str | None = None) -> dict[str, Any]:
    issue: dict[str, Any] = {"severity": severity, "code": code, "message": message}
    if item_id:
        issue["item"] = item_id
    return issue


def _tag_source(project: dict[str, Any]) -> dict[str, str] | None:
    tags = list(project.get("tech", [])) + [t for t in project.get("themes", []) if t not in project.get("tech", [])]
    if not tags:
        return None
    return {"ref": f"{project['id']}:tags", "text": "[技术标签] " + "、".join(tags)}


def _ref_sources(project: dict[str, Any], refs: list[str]) -> list[dict[str, str]]:
    all_refs = fact_refs(project)
    return [
        {"ref": source_ref_label(project["id"], ref), "text": all_refs[ref]}
        for ref in refs
        if ref in all_refs
    ]


def _dedupe_sources(sources: list[dict[str, str]]) -> list[dict[str, str]]:
    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for source in sources:
        if source["ref"] in seen:
            continue
        seen.add(source["ref"])
        out.append(source)
    return out


def _exp_sources(exp: dict[str, Any]) -> list[dict[str, str]]:
    refs = experience_refs(exp)
    return [{"ref": f"experience:{exp['id']}:{ref}", "text": text} for ref, text in refs.items()]


def build_claim_items(
    me: dict[str, Any],
    projects: list[dict[str, Any]],
    draft: dict[str, Any],
) -> list[dict[str, Any]]:
    """构建待核查条目（含各自的来源事实），既用于语义审计也用于来源映射展示。"""
    project_map = {p["id"]: p for p in projects}
    exp_map = {e["id"]: e for e in me.get("experiences", [])}
    bullets = draft.get("bullets", [])

    # 选中项目（按首次出现顺序）
    selected_pids: list[str] = []
    for b in bullets:
        if b["project_id"] not in selected_pids and b["project_id"] in project_map:
            selected_pids.append(b["project_id"])

    selected_exp_ids: list[str] = []
    for pid in selected_pids:
        exp_id = project_map[pid].get("experience")
        if exp_id in exp_map and exp_id not in selected_exp_ids:
            selected_exp_ids.append(exp_id)
    for intro in draft.get("experience_intros", []):
        exp_id = intro.get("experience_id")
        if exp_id in exp_map and exp_id not in selected_exp_ids:
            selected_exp_ids.append(exp_id)

    # 基础来源：所选 bullet 引用的事实 + 标签；若没有任何 bullet，则用全部项目事实。
    bullet_items: list[dict[str, Any]] = []
    all_bullet_sources: list[dict[str, str]] = []
    for index, bullet in enumerate(bullets, 1):
        project = project_map.get(bullet["project_id"])
        if project is None:
            continue
        ref_sources = _ref_sources(project, bullet.get("sources", []))
        sources: list[dict[str, str]] = list(ref_sources)
        tag = _tag_source(project)
        if tag:
            sources.append(tag)
        all_bullet_sources.extend(sources)
        bullet_items.append(
            {
                "id": f"bullet-{index}",
                "type": "bullet",
                "project_id": project["id"],
                "text": bullet["text"],
                "sources": sources,
            }
        )

    if not bullets:
        for pid in selected_pids or [p["id"] for p in projects]:
            project = project_map[pid]
            refs = fact_refs(project)
            all_bullet_sources.extend(
                {"ref": source_ref_label(pid, ref), "text": text} for ref, text in refs.items()
            )
            tag = _tag_source(project)
            if tag:
                all_bullet_sources.append(tag)

    # summary / headline 的来源：选中 bullet 的来源 + 选中经历概述 + 技能清单
    summary_sources = _dedupe_sources(all_bullet_sources)
    for exp_id in selected_exp_ids:
        summary_sources.extend(_exp_sources(exp_map[exp_id]))
    skill_index = 0
    for group in draft.get("skills", []):
        for item in group.get("items", []):
            skill_index += 1
            summary_sources.append({"ref": f"skill:{group.get('group', '')}:{skill_index}", "text": item})
    if not bullets and not draft.get("experience_intros"):
        for exp in me.get("experiences", []):
            summary_sources.extend(_exp_sources(exp))
    summary_sources = _dedupe_sources(summary_sources)

    items: list[dict[str, Any]] = []
    headline = draft.get("headline", "")
    if headline:
        items.append({"id": "headline", "type": "headline", "text": headline, "sources": summary_sources})
    for index, text in enumerate(draft.get("summary", []), 1):
        items.append({"id": f"summary-{index}", "type": "summary", "text": text, "sources": summary_sources})

    # 经历概述的来源：该经历 overview/metrics + 该经历下所选 bullet 的来源
    for intro in draft.get("experience_intros", []):
        exp_id = intro["experience_id"]
        exp = exp_map.get(exp_id)
        if exp is None:
            continue
        sources = _exp_sources(exp)
        for pid in selected_pids:
            if project_map[pid].get("experience") == exp_id:
                for b in bullets:
                    if b["project_id"] == pid:
                        sources.extend(_ref_sources(project_map[pid], b.get("sources", [])))
                tag = _tag_source(project_map[pid])
                if tag:
                    sources.append(tag)
        items.append(
            {
                "id": f"intro-{exp_id}",
                "type": "intro",
                "experience_id": exp_id,
                "text": intro["text"],
                "sources": _dedupe_sources(sources),
            }
        )

    items.extend(bullet_items)
    return items


def run_deterministic_audit(
    me: dict[str, Any],
    projects: list[dict[str, Any]],
    draft: dict[str, Any],
) -> list[dict[str, Any]]:
    """运行本地硬校验，返回问题列表。"""
    project_map = {p["id"]: p for p in projects}
    exp_map = {e["id"]: e for e in me.get("experiences", [])}
    issues: list[dict[str, Any]] = []
    allowed_tokens = _profile_token_set(me, projects)

    bullets = draft.get("bullets", [])
    selected_pids: list[str] = []
    for b in bullets:
        if b["project_id"] in project_map and b["project_id"] not in selected_pids:
            selected_pids.append(b["project_id"])

    # 1) bullets
    for index, bullet in enumerate(bullets, 1):
        item_id = f"bullet-{index}"
        pid = bullet["project_id"]
        project = project_map.get(pid)
        if project is None:
            issues.append(_make_issue("error", "unknown_project", f"引用了不存在的项目：{pid}", item_id))
            continue
        all_refs = fact_refs(project)
        valid_refs = [r for r in bullet.get("sources", []) if r in all_refs]
        if not bullet.get("sources"):
            issues.append(_make_issue("error", "missing_sources", "要点没有标注事实来源", item_id))
        elif len(valid_refs) != len(bullet.get("sources", [])):
            issues.append(_make_issue("error", "invalid_source", f"要点引用了不存在的事实来源：{bullet.get('sources')}", item_id))
        source_texts = [all_refs[ref] for ref in valid_refs]

        missing_numbers = extract_quantities(bullet["text"]) - extract_quantities("\n".join(source_texts))
        if missing_numbers:
            issues.append(
                _make_issue(
                    "error",
                    "unsupported_number",
                    f"数字 {', '.join(sorted(missing_numbers))} 在引用来源中找不到",
                    item_id,
                )
            )
        missing_tokens = extract_tech_tokens(bullet["text"]) - allowed_tokens
        if missing_tokens:
            issues.append(
                _make_issue(
                    "error",
                    "unsupported_tech",
                    f"技术词 {', '.join(sorted(missing_tokens))} 在资料库中找不到",
                    item_id,
                )
            )
        max_strength = max((OWNERSHIP_STRENGTH.get(effective_ownership(project, ref), 2) for ref in valid_refs), default=OWNERSHIP_STRENGTH.get(project.get("ownership", "core"), 2))
        violation = _ownership_violation(bullet["text"], max_strength, "\n".join(source_texts))
        if violation:
            issues.append(
                _make_issue(
                    "error",
                    "ownership_upgrade",
                    f"使用了“{violation}”，但引用事实的贡献级别仅为“{OWNERSHIP_LABELS.get(project.get('ownership', 'core'), '')}”或来源原文没有该措辞",
                    item_id,
                )
            )

    # 2) 定位 / 个人优势
    summary_claim_items = build_claim_items(me, projects, draft)
    summary_items = [item for item in summary_claim_items if item["type"] in ("headline", "summary")]
    if summary_items:
        # 用与 claim items 相同的来源集合做数字校验；排除技能标签来源（技能本身不含量化事实）
        facts_sources = summary_items[0]["sources"]
        fact_texts = [s["text"] for s in facts_sources if not s["ref"].startswith("skill:") and not s["ref"].endswith(":tags")]
        fact_numbers = extract_quantities("\n".join(fact_texts))
        max_strength = max(
            (OWNERSHIP_STRENGTH.get(project_map[pid].get("ownership", "core"), 2) for pid in (selected_pids or list(project_map))),
            default=0,
        )
        for item in summary_items:
            missing_numbers = extract_quantities(item["text"]) - fact_numbers
            if missing_numbers:
                issues.append(
                    _make_issue(
                        "error",
                        "unsupported_number",
                        f"数字 {', '.join(sorted(missing_numbers))} 在所选项目/经历/技能中找不到",
                        item["id"],
                    )
                )
            missing_tokens = extract_tech_tokens(item["text"]) - allowed_tokens
            if missing_tokens:
                issues.append(
                    _make_issue(
                        "error",
                        "unsupported_tech",
                        f"技术词 {', '.join(sorted(missing_tokens))} 在资料库中找不到",
                        item["id"],
                    )
                )
            violation = _ownership_violation(item["text"], max_strength, "\n".join(fact_texts))
            if violation:
                issues.append(
                    _make_issue("error", "ownership_upgrade", f"使用了“{violation}”，但所选项目不具备相应贡献级别", item["id"])
                )

    # 3) 经历概述
    for item in [i for i in summary_claim_items if i["type"] == "intro"]:
        fact_texts = [s["text"] for s in item["sources"] if not s["ref"].endswith(":tags")]
        exp_id = item.get("experience_id", "")
        exp_pids = [pid for pid in selected_pids if project_map[pid].get("experience") == exp_id]
        max_strength = max(
            (OWNERSHIP_STRENGTH.get(project_map[pid].get("ownership", "core"), 2) for pid in exp_pids),
            default=0,
        )
        missing_numbers = extract_quantities(item["text"]) - extract_quantities("\n".join(fact_texts))
        if missing_numbers:
            issues.append(
                _make_issue(
                    "error",
                    "unsupported_number",
                    f"数字 {', '.join(sorted(missing_numbers))} 在该经历概述与所选项目中找不到",
                    item["id"],
                )
            )
        missing_tokens = extract_tech_tokens(item["text"]) - allowed_tokens
        if missing_tokens:
            issues.append(
                _make_issue(
                    "error",
                    "unsupported_tech",
                    f"技术词 {', '.join(sorted(missing_tokens))} 在资料库中找不到",
                    item["id"],
                )
            )
        violation = _ownership_violation(item["text"], max_strength, "\n".join(fact_texts))
        if violation:
            issues.append(
                _make_issue("error", "ownership_upgrade", f"使用了“{violation}”，但该经历下所选项目不具备相应贡献级别", item["id"])
            )

    # 4) 技能只能来自 me.skills；若 me.skills 为空，则只能来自所选项目的 tech
    profile_skills = {g["group"]: set(g["items"]) for g in me.get("skills", [])}
    if profile_skills:
        for group in draft.get("skills", []):
            group_name = group.get("group", "")
            if group_name not in profile_skills:
                issues.append(_make_issue("error", "unsupported_skill", f"技能分组“{group_name}”不在 me.yaml 的 skills 中"))
                continue
            for item in group.get("items", []):
                if item not in profile_skills[group_name]:
                    issues.append(
                        _make_issue("error", "unsupported_skill", f"技能条目“{item}”不在 me.yaml 的“{group_name}”分组中")
                    )
    else:
        allowed_tech: set[str] = set()
        for pid in selected_pids:
            allowed_tech.update(project_map[pid].get("tech", []))
        for group in draft.get("skills", []):
            for item in group.get("items", []):
                if item not in allowed_tech:
                    issues.append(_make_issue("error", "unsupported_skill", f"技能条目“{item}”不在所选项目的 tech 中"))

    # 5) 没有任何可显示内容
    if not draft.get("summary") and not draft.get("bullets") and not draft.get("experience_intros"):
        issues.append(_make_issue("error", "empty_resume", "草稿没有生成任何可用的个人优势或经历要点"))

    return issues


def merge_semantic_verdicts(
    items: list[dict[str, Any]],
    verdicts: list[dict[str, str]],
) -> list[dict[str, Any]]:
    """把模型语义核查结果转成问题列表，并返回给报告使用。"""
    verdict_map = {v["id"]: v for v in verdicts}
    issues: list[dict[str, Any]] = []
    for item in items:
        verdict = verdict_map.get(item["id"])
        if verdict is None:
            issues.append(
                _make_issue("warning", "semantic_missing", "模型没有返回这一条的语义核查结果", item["id"])
            )
            continue
        if verdict["verdict"] == "unsupported":
            issues.append(
                _make_issue("error", "semantic_unsupported", f"语义核查认为缺乏依据：{verdict.get('reason', '')}", item["id"])
            )
        elif verdict["verdict"] == "partial":
            issues.append(
                _make_issue("warning", "semantic_partial", f"语义核查认为部分表述超出依据：{verdict.get('reason', '')}", item["id"])
            )
    return issues


def summarize_issues(issues: list[dict[str, Any]]) -> dict[str, int]:
    errors = sum(1 for issue in issues if issue.get("severity") == "error")
    warnings = sum(1 for issue in issues if issue.get("severity") == "warning")
    return {"errors": errors, "warnings": warnings, "total": len(issues)}


def _table_cell(text: Any) -> str:
    return " ".join(str(text or "").split()).replace("|", "\\|")


def render_audit_markdown(
    audit: dict[str, Any],
    *,
    analysis: dict[str, Any] | None = None,
    match: dict[str, Any] | None = None,
) -> str:
    """把审计结果和来源映射渲染成 Markdown 报告。"""
    issues = audit.get("issues", [])
    counts = summarize_issues(issues)
    lines: list[str] = ["# 简历审计报告", ""]
    verdict = "通过" if counts["errors"] == 0 else "存在需修正项"
    lines.append(f"结论：**{verdict}**（{counts['errors']} 个错误，{counts['warnings']} 个警告）")
    lines.append("")
    semantic = audit.get("semantic", {})
    if semantic.get("checked"):
        lines.append("语义核查：已完成（模型独立核查）。")
    elif semantic.get("skipped_reason"):
        lines.append(f"语义核查：未执行（{semantic['skipped_reason']}）。")
    lines.append("")

    lines.extend(["## 问题清单", ""])
    if issues:
        for issue in issues:
            level = "错误" if issue.get("severity") == "error" else "警告"
            where = f"（`{issue['item']}`）" if issue.get("item") else ""
            lines.append(f"- **[{level}]** {where} {issue.get('message', '')}")
    else:
        lines.append("未发现问题。")
    lines.append("")

    lines.extend(["## 要点与事实来源", "", "| 条目 | 内容 | 事实来源 | 语义核查 |", "| --- | --- | --- | --- |"])
    verdicts = {v["id"]: v for v in semantic.get("verdicts", [])}
    for item in audit.get("items", []):
        refs = "、".join(source.get("ref", "") for source in item.get("sources", [])) or "—"
        v = verdicts.get(item["id"])
        v_text = VERDICT_LABELS.get(v["verdict"], v["verdict"]) if v else "未核查"
        lines.append(
            "| {id} | {text} | {refs} | {v} |".format(
                id=_table_cell(item["id"]),
                text=_table_cell(item.get("text", "")),
                refs=_table_cell(refs),
                v=_table_cell(v_text),
            )
        )
    lines.append("")

    if analysis and match:
        lines.extend(["## JD 要求覆盖", "", "| 编号 | 要求 | 匹配程度 | 匹配项目 |", "| --- | --- | --- | --- |"])
        req_map = {r["id"]: r for r in analysis.get("requirements", [])}
        project_names = {p.get("id"): p.get("name", p.get("id")) for p in audit.get("_projects", [])} if audit.get("_projects") else {}
        for m in match.get("matches", []):
            req = req_map.get(m["requirement_id"], {})
            names = "、".join(project_names.get(pid, pid) for pid in m.get("project_ids", [])) or "—"
            lines.append(
                "| {id} | {text} | {strength} | {projects} |".format(
                    id=_table_cell(m["requirement_id"]),
                    text=_table_cell(req.get("text", "")),
                    strength=_table_cell({"strong": "强匹配", "partial": "部分匹配", "gap": "缺口"}.get(m.get("strength", ""), m.get("strength", ""))),
                    projects=_table_cell(names),
                )
            )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
