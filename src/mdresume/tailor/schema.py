"""项目库与个人资料的数据结构、规范化和校验。

这里不依赖 PyYAML，也不调用模型，方便单独测试。
"""

from __future__ import annotations

import re
from typing import Any, Iterable

KINDS = ("work", "personal", "academic")
KIND_LABELS = {"work": "工作", "personal": "个人", "academic": "学术"}

OWNERSHIP_LEVELS = ("led", "owned", "core", "participated")
OWNERSHIP_LABELS = {
    "led": "主导",
    "owned": "负责",
    "core": "核心参与",
    "participated": "参与",
}
OWNERSHIP_STRENGTH = {"led": 4, "owned": 3, "core": 2, "participated": 1}

STRENGTHS = ("strong", "partial", "gap")
STRENGTH_LABELS = {"strong": "强匹配", "partial": "部分匹配", "gap": "缺口"}

REQUIREMENT_CATEGORIES = ("hard_skill", "domain", "responsibility", "soft_skill", "bonus")
CATEGORY_LABELS = {
    "hard_skill": "硬技能",
    "domain": "领域经验",
    "responsibility": "职责",
    "soft_skill": "软技能",
    "bonus": "加分项",
}
PRIORITIES = ("must", "preferred", "nice")
PRIORITY_LABELS = {"must": "必须", "preferred": "优先", "nice": "加分"}

PAGE_BULLET_BUDGET = {1: 5, 2: 11}
PAGE_SUMMARY_BUDGET = {1: 2, 2: 3}

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
PERIOD_RE = re.compile(r"^\d{4}(?:-(?:0[1-9]|1[0-2]))?$")
_PRESENT_WORDS = {"present", "now", "至今", "现在", "目前", "今"}
_SOURCE_RE = re.compile(r"^(summary|bg|background|[arm]\d+)$", re.I)

TEXT_FIELDS = (
    "id",
    "name",
    "kind",
    "ownership",
    "summary",
    "background",
)


class SchemaError(ValueError):
    """数据结构不合法；errors 是逐条中文说明。"""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("；".join(errors))


def _is_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _one_line(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


_LIST_PREFIX_RE = re.compile(r"^\s*(?:[-*•]+|\d+[.)、])\s+")


def _generated_line(value: Any) -> str:
    """清理模型生成的单行文本：合并空白，并去掉误加的列表前缀。"""
    text = _one_line(str(value or ""))
    return _LIST_PREFIX_RE.sub("", text).strip()


def _check_line(value: str, path: str, errors: list[str]) -> None:
    if "\n" in value or "\r" in value:
        errors.append(f"{path} 不能包含换行，请拆成多条")


def _warn_unknown(data: dict[str, Any], allowed: Iterable[str], path: str, warnings: list[str]) -> None:
    allowed_set = set(allowed)
    for key in data:
        if key not in allowed_set:
            where = f"{path}.{key}" if path else str(key)
            warnings.append(f"{where} 不是已知字段，已忽略")


def _clean_optional_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str):
        return ""
    return _one_line(value)


def _normalize_id(value: Any, path: str, errors: list[str]) -> str:
    ident = str(value).strip().lower() if value is not None else ""
    if not ident:
        errors.append(f"{path} 缺少 id")
    elif not ID_RE.match(ident):
        errors.append(f"{path}.id 只能包含小写字母、数字和短横线，且以字母或数字开头：{ident}")
    return ident


def normalize_period(value: Any, path: str, errors: list[str], *, required: bool) -> dict[str, str] | None:
    """把 period 规范为 {start, end}；end 可以是 present。"""
    if value is None:
        if required:
            errors.append(f"{path}.period 必填，格式如 {{start: '2024-07', end: present}}")
        return None
    if not isinstance(value, dict):
        errors.append(f"{path}.period 应为包含 start 和 end 的映射")
        return None
    start = str(value.get("start", "")).strip()
    end_raw = str(value.get("end", "")).strip()
    if not start:
        errors.append(f"{path}.period.start 不能为空")
    elif not PERIOD_RE.match(start):
        errors.append(f"{path}.period.start 应为 YYYY 或 YYYY-MM：{start}")
    if not end_raw:
        errors.append(f"{path}.period.end 不能为空（至今请写 present）")
        end = ""
    else:
        end = "present" if end_raw.lower() in _PRESENT_WORDS else end_raw
        if end != "present" and not PERIOD_RE.match(end):
            errors.append(f"{path}.period.end 应为 YYYY、YYYY-MM 或 present：{end_raw}")
    if start and end and end != "present" and end < start:
        errors.append(f"{path}.period 的结束时间早于开始时间")
    return {"start": start, "end": end}


def format_period(period: dict[str, str] | None) -> str:
    if not period:
        return ""
    start = period.get("start", "").replace("-", ".")
    end_raw = period.get("end", "")
    end = "至今" if end_raw == "present" else end_raw.replace("-", ".")
    return f"{start} – {end}".strip()


def period_start_key(period: dict[str, str] | None) -> tuple[int, int]:
    if not period or not period.get("start"):
        return (0, 0)
    parts = period["start"].split("-")
    try:
        year = int(parts[0])
        month = int(parts[1]) if len(parts) > 1 else 0
    except ValueError:
        return (0, 0)
    return (year, month)


def normalize_metric(value: Any, path: str, errors: list[str]) -> dict[str, str] | None:
    if not isinstance(value, dict):
        errors.append(f"{path} 应为包含 label 和 value 的映射")
        return None
    label = _clean_optional_text(value.get("label"))
    metric_value = _clean_optional_text(value.get("value"))
    scope = _clean_optional_text(value.get("scope"))
    if not label:
        errors.append(f"{path}.label 不能为空")
    if not metric_value:
        errors.append(f"{path}.value 不能为空")
    if not label or not metric_value:
        return None
    out = {"label": label, "value": metric_value}
    if scope:
        out["scope"] = scope
    return out


def metric_text(metric: dict[str, str]) -> str:
    text = f"{metric['label']}：{metric['value']}"
    if metric.get("scope"):
        text += f"（{metric['scope']}）"
    return text


def normalize_link(value: Any, path: str, errors: list[str]) -> dict[str, str] | None:
    if not isinstance(value, dict):
        errors.append(f"{path} 应为包含 label 和 url 的映射")
        return None
    label = _clean_optional_text(value.get("label")) or "链接"
    url = str(value.get("url", "")).strip()
    if not re.match(r"^https?://", url, re.I):
        errors.append(f"{path}.url 必须以 http:// 或 https:// 开头")
        return None
    return {"label": label, "url": url}


def normalize_action(value: Any, path: str, errors: list[str]) -> str | dict[str, str] | None:
    if isinstance(value, str):
        text = _one_line(value)
        if not text:
            errors.append(f"{path} 不能为空")
            return None
        _check_line(text, path, errors)
        return text
    if isinstance(value, dict):
        text = _clean_optional_text(value.get("text"))
        if not text:
            errors.append(f"{path}.text 不能为空")
            return None
        _check_line(text, path, errors)
        ownership = value.get("ownership")
        if ownership is None or ownership == "":
            return text
        ownership = str(ownership).strip().lower()
        if ownership not in OWNERSHIP_LEVELS:
            errors.append(f"{path}.ownership 只能是 {' / '.join(OWNERSHIP_LEVELS)}：{ownership}")
            return None
        return {"text": text, "ownership": ownership}
    errors.append(f"{path} 应为字符串，或包含 text（以及可选 ownership）的映射")
    return None


def action_text(action: str | dict[str, str]) -> str:
    return action if isinstance(action, str) else action["text"]


def _normalize_string_list(value: Any, path: str, errors: list[str]) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        errors.append(f"{path} 应为列表")
        return []
    out: list[str] = []
    for i, item in enumerate(value):
        if not _is_text(item):
            errors.append(f"{path}[{i}] 应为非空字符串")
            continue
        text = _one_line(item)
        _check_line(text, f"{path}[{i}]", errors)
        out.append(text)
    return out


def _normalize_contacts(value: Any, path: str, errors: list[str]) -> list[str | dict[str, str]]:
    if value is None:
        return []
    if not isinstance(value, list):
        errors.append(f"{path} 应为列表")
        return []
    out: list[str | dict[str, str]] = []
    for i, item in enumerate(value):
        item_path = f"{path}[{i}]"
        if isinstance(item, str):
            text = _one_line(item)
            if text:
                out.append(text)
            else:
                errors.append(f"{item_path} 不能为空")
        elif isinstance(item, dict):
            text = _clean_optional_text(item.get("text"))
            url = str(item.get("url", "")).strip()
            if not text:
                errors.append(f"{item_path}.text 不能为空")
            elif not re.match(r"^https?://", url, re.I):
                errors.append(f"{item_path}.url 必须以 http:// 或 https:// 开头")
            else:
                out.append({"text": text, "url": url})
        else:
            errors.append(f"{item_path} 应为字符串，或包含 text 和 url 的映射")
    return out


def empty_me() -> dict[str, Any]:
    return {"basics": {"name": "", "subtitle": "", "contacts": []}, "education": [], "experiences": [], "skills": [], "honors": []}


def normalize_me(raw: Any) -> tuple[dict[str, Any], list[str], list[str]]:
    """规范化 me.yaml；返回 (me, errors, warnings)。"""
    errors: list[str] = []
    warnings: list[str] = []
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        return empty_me(), ["me.yaml 顶层应为映射"], warnings
    _warn_unknown(raw, ("basics", "education", "experiences", "skills", "honors"), "me", warnings)
    out = empty_me()

    basics = raw.get("basics") or {}
    if not isinstance(basics, dict):
        errors.append("me.basics 应为映射")
        basics = {}
    _warn_unknown(basics, ("name", "subtitle", "contacts"), "me.basics", warnings)
    name = _clean_optional_text(basics.get("name"))
    if not name:
        errors.append("me.basics.name 不能为空（姓名）")
    out["basics"]["name"] = name
    out["basics"]["subtitle"] = _clean_optional_text(basics.get("subtitle"))
    out["basics"]["contacts"] = _normalize_contacts(basics.get("contacts"), "me.basics.contacts", errors)

    education = raw.get("education") or []
    if not isinstance(education, list):
        errors.append("me.education 应为列表")
        education = []
    for i, item in enumerate(education):
        path = f"me.education[{i}]"
        if not isinstance(item, dict):
            errors.append(f"{path} 应为映射")
            continue
        _warn_unknown(item, ("school", "location", "degree", "period"), path, warnings)
        school = _clean_optional_text(item.get("school"))
        degree = _clean_optional_text(item.get("degree"))
        period = _clean_optional_text(item.get("period"))
        location = _clean_optional_text(item.get("location"))
        if not school:
            errors.append(f"{path}.school 不能为空")
        if not degree:
            errors.append(f"{path}.degree 不能为空")
        if not period:
            errors.append(f"{path}.period 不能为空（例如 2017–2019）")
        if school and degree and period:
            entry = {"school": school, "degree": degree, "period": period}
            if location:
                entry["location"] = location
            out["education"].append(entry)

    experiences = raw.get("experiences") or []
    if not isinstance(experiences, list):
        errors.append("me.experiences 应为列表")
        experiences = []
    seen_exp: set[str] = set()
    for i, item in enumerate(experiences):
        path = f"me.experiences[{i}]"
        if not isinstance(item, dict):
            errors.append(f"{path} 应为映射")
            continue
        _warn_unknown(item, ("id", "company", "unit", "role", "location", "period", "overview", "metrics"), path, warnings)
        exp_id = _normalize_id(item.get("id"), path, errors)
        if exp_id and exp_id in seen_exp:
            errors.append(f"{path}.id 重复：{exp_id}")
        if exp_id:
            seen_exp.add(exp_id)
        company = _clean_optional_text(item.get("company"))
        role = _clean_optional_text(item.get("role"))
        if not company:
            errors.append(f"{path}.company 不能为空")
        if not role:
            errors.append(f"{path}.role 不能为空")
        period = normalize_period(item.get("period"), path, errors, required=True)
        overview = _normalize_string_list(item.get("overview"), f"{path}.overview", errors)
        metrics_raw = item.get("metrics") or []
        if not isinstance(metrics_raw, list):
            errors.append(f"{path}.metrics 应为列表")
            metrics_raw = []
        metrics = []
        for j, metric in enumerate(metrics_raw):
            normalized = normalize_metric(metric, f"{path}.metrics[{j}]", errors)
            if normalized:
                metrics.append(normalized)
        if exp_id and company and role and period:
            entry: dict[str, Any] = {
                "id": exp_id,
                "company": company,
                "role": role,
                "period": period,
                "overview": overview,
                "metrics": metrics,
            }
            unit = _clean_optional_text(item.get("unit"))
            location = _clean_optional_text(item.get("location"))
            if unit:
                entry["unit"] = unit
            if location:
                entry["location"] = location
            out["experiences"].append(entry)

    skills = raw.get("skills") or []
    if not isinstance(skills, list):
        errors.append("me.skills 应为列表")
        skills = []
    seen_groups: set[str] = set()
    for i, item in enumerate(skills):
        path = f"me.skills[{i}]"
        if not isinstance(item, dict):
            errors.append(f"{path} 应为包含 group 和 items 的映射")
            continue
        _warn_unknown(item, ("group", "items"), path, warnings)
        group = _clean_optional_text(item.get("group"))
        items = _normalize_string_list(item.get("items"), f"{path}.items", errors)
        if not group:
            errors.append(f"{path}.group 不能为空")
        if not items:
            errors.append(f"{path}.items 不能为空")
        if group and items:
            if group in seen_groups:
                errors.append(f"{path}.group 重复：{group}")
            seen_groups.add(group)
            out["skills"].append({"group": group, "items": items})

    out["honors"] = _normalize_string_list(raw.get("honors"), "me.honors", errors)
    return out, errors, warnings


def normalize_project(
    raw: Any,
    path: str = "project",
    *,
    experience_ids: set[str] | None = None,
) -> tuple[dict[str, Any] | None, list[str], list[str]]:
    """规范化单张项目卡。experience_ids 不为 None 时校验工作经历引用是否存在。"""
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(raw, dict):
        return None, [f"{path} 应为映射"], warnings
    _warn_unknown(
        raw,
        (
            "id",
            "name",
            "kind",
            "experience",
            "period",
            "ownership",
            "summary",
            "background",
            "actions",
            "results",
            "metrics",
            "tech",
            "themes",
            "links",
        ),
        path,
        warnings,
    )

    ident = _normalize_id(raw.get("id"), path, errors)
    name = _clean_optional_text(raw.get("name"))
    if not name:
        errors.append(f"{path}.name 不能为空")

    kind = str(raw.get("kind", "work")).strip().lower()
    if kind not in KINDS:
        errors.append(f"{path}.kind 只能是 {' / '.join(KINDS)}：{kind}")

    ownership = str(raw.get("ownership", "core")).strip().lower()
    if ownership not in OWNERSHIP_LEVELS:
        errors.append(f"{path}.ownership 只能是 {' / '.join(OWNERSHIP_LEVELS)}：{ownership}")
        ownership = "core"

    exp_id_raw = raw.get("experience")
    exp_id = str(exp_id_raw).strip().lower() if exp_id_raw not in (None, "") else ""
    if kind == "work":
        if not exp_id:
            errors.append(f"{path}.experience 必填：工作项目需指向 me.yaml 中的一段工作经历")
        elif experience_ids is not None and exp_id not in experience_ids:
            errors.append(f"{path}.experience 引用了不存在的经历：{exp_id}")
    elif exp_id:
        errors.append(f"{path}.experience 只有 work 类型项目才能填写")

    period = normalize_period(raw.get("period"), path, errors, required=False)
    if kind in KINDS and kind != "work" and period is None:
        warnings.append(f"{path} 非工作项目没有 period，简历中将不显示时间（建议补充）")

    summary = _clean_optional_text(raw.get("summary"))
    if not summary:
        errors.append(f"{path}.summary 不能为空")
    background = _clean_optional_text(raw.get("background"))

    actions_raw = raw.get("actions")
    actions: list[str | dict[str, str]] = []
    if not isinstance(actions_raw, list) or not actions_raw:
        errors.append(f"{path}.actions 至少需要一条")
    else:
        for j, action in enumerate(actions_raw):
            normalized_action = normalize_action(action, f"{path}.actions[{j}]", errors)
            if normalized_action is not None:
                actions.append(normalized_action)

    results = _normalize_string_list(raw.get("results"), f"{path}.results", errors)
    metrics_raw = raw.get("metrics") or []
    metrics: list[dict[str, str]] = []
    if not isinstance(metrics_raw, list):
        errors.append(f"{path}.metrics 应为列表")
        metrics_raw = []
    for j, metric in enumerate(metrics_raw):
        normalized_metric = normalize_metric(metric, f"{path}.metrics[{j}]", errors)
        if normalized_metric:
            metrics.append(normalized_metric)

    tech = _normalize_string_list(raw.get("tech"), f"{path}.tech", errors)
    themes = _normalize_string_list(raw.get("themes"), f"{path}.themes", errors)

    links_raw = raw.get("links") or []
    links: list[dict[str, str]] = []
    if not isinstance(links_raw, list):
        errors.append(f"{path}.links 应为列表")
        links_raw = []
    for j, link in enumerate(links_raw):
        normalized_link = normalize_link(link, f"{path}.links[{j}]", errors)
        if normalized_link:
            links.append(normalized_link)

    if errors:
        return None, errors, warnings

    project: dict[str, Any] = {"id": ident, "name": name, "kind": kind}
    if kind == "work":
        project["experience"] = exp_id
    if period:
        project["period"] = period
    project["ownership"] = ownership
    project["summary"] = summary
    if background:
        project["background"] = background
    project["actions"] = actions
    project["results"] = results
    project["metrics"] = metrics
    project["tech"] = tech
    project["themes"] = themes
    if links:
        project["links"] = links
    if not tech and not themes:
        warnings.append(f"{path} 既没有 tech 也没有 themes，匹配时会缺少标签")
    return project, errors, warnings


def normalize_projects(
    raw: Any,
    experiences: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """规范化项目列表；raw 可以是顶层 projects 列表，也可以是 {projects: [...]}。"""
    errors: list[str] = []
    warnings: list[str] = []
    if raw is None:
        items: list[Any] = []
    elif isinstance(raw, dict):
        items = raw.get("projects") or []
        if not isinstance(items, list):
            return [], ["projects 应为列表"], warnings
    elif isinstance(raw, list):
        items = raw
    else:
        return [], ["projects.yaml 顶层应为包含 projects 的映射"], warnings

    exp_ids = {e["id"] for e in experiences} if experiences is not None else None
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for i, item in enumerate(items):
        project, item_errors, item_warnings = normalize_project(item, f"projects[{i}]", experience_ids=exp_ids)
        errors.extend(item_errors)
        warnings.extend(item_warnings)
        if project is None:
            continue
        if project["id"] in seen:
            errors.append(f"projects[{i}].id 重复：{project['id']}")
            continue
        seen.add(project["id"])
        out.append(project)
    return out, errors, warnings


def normalize_source_ref(ref: Any, project_id: str) -> str | None:
    """把模型给出的来源引用规范为 a1 / r1 / m1 / summary / bg。"""
    if not isinstance(ref, str):
        return None
    text = ref.strip()
    if ":" in text:
        prefix, _, rest = text.partition(":")
        if prefix.strip() == project_id:
            text = rest.strip()
    text = text.strip().lower()
    if _SOURCE_RE.match(text):
        if text == "background":
            return "bg"
        return text
    return None


def fact_refs(project: dict[str, Any]) -> dict[str, str]:
    """项目卡内可供引用的事实：summary / bg / aN / rN / mN。"""
    refs: dict[str, str] = {"summary": project.get("summary", "")}
    if project.get("background"):
        refs["bg"] = project["background"]
    for i, action in enumerate(project.get("actions", []), 1):
        refs[f"a{i}"] = action_text(action)
    for i, result in enumerate(project.get("results", []), 1):
        refs[f"r{i}"] = result
    for i, metric in enumerate(project.get("metrics", []), 1):
        refs[f"m{i}"] = metric_text(metric)
    return refs


def experience_refs(experience: dict[str, Any]) -> dict[str, str]:
    refs: dict[str, str] = {}
    for i, item in enumerate(experience.get("overview", []), 1):
        refs[f"o{i}"] = item
    for i, metric in enumerate(experience.get("metrics", []), 1):
        refs[f"m{i}"] = metric_text(metric)
    return refs


def source_ref_label(project_id: str, ref: str) -> str:
    return f"{project_id}:{ref}"


def effective_ownership(project: dict[str, Any], ref: str) -> str:
    """引用事实对应的贡献级别；动作可覆盖项目默认值。"""
    if ref.startswith("a"):
        try:
            index = int(ref[1:]) - 1
        except ValueError:
            return project.get("ownership", "core")
        actions = project.get("actions", [])
        if 0 <= index < len(actions):
            action = actions[index]
            if isinstance(action, dict):
                return action.get("ownership") or project.get("ownership", "core")
    return project.get("ownership", "core")


def project_period(project: dict[str, Any], experiences_by_id: dict[str, dict[str, Any]] | None = None) -> dict[str, str] | None:
    if project.get("period"):
        return project["period"]
    exp_id = project.get("experience")
    if exp_id and experiences_by_id and exp_id in experiences_by_id:
        return experiences_by_id[exp_id].get("period")
    return None


def sorted_experiences(experiences: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(experiences, key=lambda e: period_start_key(e.get("period")), reverse=True)


def find_duplicate_ids(projects: list[dict[str, Any]]) -> list[str]:
    seen: set[str] = set()
    dup: list[str] = []
    for p in projects:
        ident = p.get("id", "")
        if ident in seen and ident not in dup:
            dup.append(ident)
        seen.add(ident)
    return dup


# ---- 需求与草稿的规范化（供 LLM 输出校验用） ----

_STRENGTH_ALIASES = {
    "strong": "strong",
    "high": "strong",
    "强": "strong",
    "强匹配": "strong",
    "partial": "partial",
    "medium": "partial",
    "部分": "partial",
    "部分匹配": "partial",
    "gap": "gap",
    "none": "gap",
    "missing": "gap",
    "weak": "gap",
    "缺口": "gap",
}
_PRIORITY_ALIASES = {
    "must": "must",
    "required": "must",
    "must-have": "must",
    "必须": "must",
    "必须满足": "must",
    "preferred": "preferred",
    "plus": "preferred",
    "优先": "preferred",
    "优先满足": "preferred",
    "nice": "nice",
    "nice-to-have": "nice",
    "bonus": "nice",
    "加分": "nice",
    "加分项": "nice",
}
_CATEGORY_ALIASES = {
    "hard_skill": "hard_skill",
    "hard": "hard_skill",
    "skill": "hard_skill",
    "硬技能": "hard_skill",
    "domain": "domain",
    "experience": "domain",
    "领域经验": "domain",
    "responsibility": "responsibility",
    "职责": "responsibility",
    "soft_skill": "soft_skill",
    "soft": "soft_skill",
    "软技能": "soft_skill",
    "bonus": "bonus",
    "加分项": "bonus",
}


def validate_jd_analysis(data: Any) -> dict[str, Any]:
    """校验 JD 分析结果，返回规范化字典；不合格时抛 ValueError。"""
    if not isinstance(data, dict):
        raise ValueError("JD 分析结果应为 JSON 对象")
    raw_reqs = data.get("requirements")
    if not isinstance(raw_reqs, list) or not raw_reqs:
        raise ValueError("JD 分析结果的 requirements 至少需要一条")
    requirements: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for i, raw in enumerate(raw_reqs[:12], 1):
        if not isinstance(raw, dict):
            continue
        text = _clean_optional_text(raw.get("text") or raw.get("requirement"))
        if not text:
            continue
        req_id = str(raw.get("id") or f"R{i}").strip().upper()
        if req_id in seen_ids:
            req_id = f"R{i}"
        seen_ids.add(req_id)
        priority_raw = str(raw.get("priority", "preferred")).strip().lower()
        category_raw = str(raw.get("category", "domain")).strip().lower()
        requirements.append(
            {
                "id": req_id,
                "text": text,
                "category": _CATEGORY_ALIASES.get(category_raw, "domain"),
                "priority": _PRIORITY_ALIASES.get(priority_raw, "preferred"),
                "evidence": _clean_optional_text(raw.get("evidence")),
            }
        )
    if not requirements:
        raise ValueError("JD 分析结果没有有效的 requirements")
    keywords_raw = data.get("keywords") or []
    keywords: list[str] = []
    if isinstance(keywords_raw, list):
        keywords = [_one_line(str(k)) for k in keywords_raw if isinstance(k, (str, int, float)) and str(k).strip()]
    return {
        "role_title": _clean_optional_text(data.get("role_title")),
        "company": _clean_optional_text(data.get("company")),
        "summary": _clean_optional_text(data.get("summary")),
        "requirements": requirements,
        "keywords": keywords[:20],
    }


def validate_match(
    data: Any,
    analysis: dict[str, Any],
    projects: list[dict[str, Any]],
) -> dict[str, Any]:
    """校验匹配结果；不存在的项目/需求会被过滤，缺失的需求按缺口补齐。"""
    if not isinstance(data, dict):
        raise ValueError("匹配结果应为 JSON 对象")
    req_ids = [r["id"] for r in analysis.get("requirements", [])]
    req_by_id = {r["id"]: r for r in analysis.get("requirements", [])}
    project_ids = {p["id"] for p in projects}

    matches_by_req: dict[str, dict[str, Any]] = {}
    raw_matches = data.get("matches") or []
    if not isinstance(raw_matches, list):
        raise ValueError("匹配结果的 matches 应为列表")
    for raw in raw_matches:
        if not isinstance(raw, dict):
            continue
        req_id = str(raw.get("requirement_id", "")).strip().upper()
        if req_id not in req_by_id:
            continue
        raw_ids = raw.get("project_ids") or []
        if isinstance(raw_ids, str):
            raw_ids = [raw_ids]
        ids: list[str] = []
        for pid in raw_ids if isinstance(raw_ids, list) else []:
            pid = str(pid).strip()
            if pid in project_ids and pid not in ids:
                ids.append(pid)
        strength_raw = str(raw.get("strength", "")).strip().lower()
        strength = _STRENGTH_ALIASES.get(strength_raw, "partial" if ids else "gap")
        if not ids:
            strength = "gap"
        if strength == "gap":
            ids = []
        entry = {
            "requirement_id": req_id,
            "project_ids": ids,
            "strength": strength,
            "reason": _clean_optional_text(raw.get("reason")),
        }
        if req_id not in matches_by_req or len(ids) > len(matches_by_req[req_id]["project_ids"]):
            matches_by_req[req_id] = entry

    matches = []
    for req_id in req_ids:
        if req_id in matches_by_req:
            matches.append(matches_by_req[req_id])
        else:
            matches.append(
                {
                    "requirement_id": req_id,
                    "project_ids": [],
                    "strength": "gap",
                    "reason": "模型未返回该项匹配结果",
                }
            )

    ranking: list[dict[str, Any]] = []
    seen_rank: set[str] = set()
    raw_ranking = data.get("project_ranking") or data.get("project_scores") or []
    if isinstance(raw_ranking, list):
        for raw in raw_ranking:
            if not isinstance(raw, dict):
                continue
            pid = str(raw.get("project_id", "")).strip()
            if pid not in project_ids or pid in seen_rank:
                continue
            seen_rank.add(pid)
            try:
                score = int(round(float(raw.get("score", 0))))
            except (TypeError, ValueError):
                score = 0
            ranking.append({"project_id": pid, "score": max(0, min(100, score)), "reason": _clean_optional_text(raw.get("reason"))})
    ranking.sort(key=lambda x: x["score"], reverse=True)

    raw_gaps = data.get("gaps") or []
    advice_by_req: dict[str, str] = {}
    if isinstance(raw_gaps, list):
        for gap in raw_gaps:
            if not isinstance(gap, dict):
                continue
            req_id = str(gap.get("requirement_id", "")).strip().upper()
            advice = _clean_optional_text(gap.get("advice") or gap.get("suggestion"))
            if req_id in req_by_id and advice:
                advice_by_req[req_id] = advice
    gaps = []
    for match in matches:
        if match["strength"] == "gap":
            req_id = match["requirement_id"]
            gaps.append(
                {
                    "requirement_id": req_id,
                    "text": req_by_id[req_id]["text"],
                    "advice": advice_by_req.get(req_id, "项目库中暂无直接证据，请勿在简历中虚构；可考虑补充真实项目或仅作弱相关表述。"),
                }
            )
    return {"matches": matches, "project_ranking": ranking, "gaps": gaps}


def validate_draft(
    data: Any,
    *,
    me: dict[str, Any],
    projects: list[dict[str, Any]],
    pages: int,
) -> dict[str, Any]:
    """校验选材与改写草稿；结构错误抛 ValueError，预算超出则裁剪。"""
    if not isinstance(data, dict):
        raise ValueError("草稿应为 JSON 对象")
    project_map = {p["id"]: p for p in projects}
    exp_ids = {e["id"] for e in me.get("experiences", [])}

    raw_summary = data.get("summary") or []
    if isinstance(raw_summary, str):
        raw_summary = [raw_summary]
    if not isinstance(raw_summary, list):
        raise ValueError("草稿的 summary 应为字符串列表")
    summary = [_generated_line(s) for s in raw_summary if _is_text(s)]
    summary = [s for s in summary if s][: PAGE_SUMMARY_BUDGET.get(pages, 3)]

    # 技能只能从 me.skills 里选；me.skills 为空时可以选中所引用项目的 tech。
    skills_catalog: dict[str, list[str]] = {g["group"]: g["items"] for g in me.get("skills", [])}
    raw_skills = data.get("skills") or []
    selected_skills: list[dict[str, Any]] = []
    if isinstance(raw_skills, list) and skills_catalog:
        for raw in raw_skills:
            if not isinstance(raw, dict):
                continue
            group = _clean_optional_text(raw.get("group"))
            if group not in skills_catalog:
                continue
            raw_items = raw.get("items") or []
            if isinstance(raw_items, str):
                raw_items = [raw_items]
            if not isinstance(raw_items, list):
                continue
            items: list[str] = []
            for item in raw_items:
                text = _clean_optional_text(item)
                if text in skills_catalog[group] and text not in items:
                    items.append(text)
            if items:
                selected_skills.append({"group": group, "items": items})
    elif not skills_catalog:
        # 没有分组技能时，从最终所选项目的 tech 汇总一组。
        pass

    raw_intros = data.get("experience_intros") or []
    intros: list[dict[str, str]] = []
    if isinstance(raw_intros, dict):
        raw_intros = [{"experience_id": k, "text": v} for k, v in raw_intros.items()]
    if isinstance(raw_intros, list):
        seen_intro: set[str] = set()
        for raw in raw_intros:
            if not isinstance(raw, dict):
                continue
            exp_id = str(raw.get("experience_id", "")).strip().lower()
            text = _generated_line(raw.get("text", ""))
            if exp_id in exp_ids and text and exp_id not in seen_intro:
                seen_intro.add(exp_id)
                intros.append({"experience_id": exp_id, "text": text})

    raw_bullets = data.get("bullets") or []
    if not isinstance(raw_bullets, list):
        raise ValueError("草稿的 bullets 应为列表")
    bullets: list[dict[str, Any]] = []
    invalid_refs: list[str] = []
    unknown_projects: list[str] = []
    for raw in raw_bullets:
        if not isinstance(raw, dict):
            continue
        pid = str(raw.get("project_id", "")).strip()
        text = _generated_line(raw.get("text", ""))
        if not pid or not text:
            continue
        if pid not in project_map:
            unknown_projects.append(pid)
            continue
        project = project_map[pid]
        refs_valid = set(fact_refs(project).keys())
        raw_sources = raw.get("sources") or []
        if isinstance(raw_sources, str):
            raw_sources = re.split(r"[,，\s]+", raw_sources)
        sources: list[str] = []
        if isinstance(raw_sources, list):
            for raw_ref in raw_sources:
                if not isinstance(raw_ref, str):
                    continue
                # 模型偶尔把多个引用写进一个字符串
                for piece in re.split(r"[,，;；\s]+", raw_ref.strip()):
                    normalized_ref = normalize_source_ref(piece, pid)
                    if normalized_ref is None:
                        invalid_refs.append(f"{pid}:{piece}")
                    elif normalized_ref not in refs_valid:
                        invalid_refs.append(f"{pid}:{piece}")
                    elif normalized_ref not in sources:
                        sources.append(normalized_ref)
        if not sources:
            invalid_refs.append(f"{pid}（缺少有效 sources）")
        bullets.append({"project_id": pid, "text": text, "sources": sources})
    if unknown_projects:
        raise ValueError(f"草稿引用了不存在的项目：{', '.join(sorted(set(unknown_projects)))}")
    invalid_refs = sorted(set(invalid_refs))
    if invalid_refs:
        raise ValueError(f"草稿引用不存在的事实来源：{', '.join(invalid_refs)}")
    if not bullets and not intros:
        raise ValueError("草稿没有任何经历要点（bullets / experience_intros）")

    budget = PAGE_BULLET_BUDGET.get(pages, 11)
    bullets = bullets[:budget]

    # 选好 bullet 后，若 me.skills 为空，则从涉及的项目汇总 tech。
    if not skills_catalog:
        selected_pids = []
        for b in bullets:
            if b["project_id"] not in selected_pids:
                selected_pids.append(b["project_id"])
        tech: list[str] = []
        for pid in selected_pids:
            for item in project_map[pid].get("tech", []):
                if item not in tech:
                    tech.append(item)
        if tech:
            selected_skills = [{"group": "相关技术", "items": tech}]
    # 模型没有返回可用技能时，保留资料库里全部技能（保证有技能栏，且全部真实）。
    if skills_catalog and not selected_skills:
        selected_skills = [{"group": g["group"], "items": list(g["items"])} for g in me.get("skills", [])]

    return {
        "headline": _generated_line(data.get("headline")),
        "summary": summary,
        "skills": selected_skills,
        "experience_intros": intros,
        "bullets": bullets,
        "notes": _clean_optional_text(data.get("notes")),
    }


def validate_extracted_project(
    data: Any,
    *,
    me: dict[str, Any],
    projects: list[dict[str, Any]],
) -> dict[str, Any]:
    """校验从项目笔记中提取的结果。返回 {experience_id?, new_experience?, project}。"""
    if not isinstance(data, dict):
        raise ValueError("提取结果应为 JSON 对象")
    project_raw = data.get("project")
    if not isinstance(project_raw, dict):
        raise ValueError("提取结果缺少 project 对象")
    exp_ids = {e["id"] for e in me.get("experiences", [])}
    existing_ids = {p["id"] for p in projects}
    kind = str(project_raw.get("kind", "work")).strip().lower()
    if kind not in KINDS:
        kind = "work"
    project_raw = dict(project_raw)
    project_raw["kind"] = kind

    new_exp_raw = data.get("new_experience")
    new_exp: dict[str, Any] | None = None
    exp_id = str(data.get("experience_id") or project_raw.get("experience") or "").strip().lower()
    if kind == "work":
        if isinstance(new_exp_raw, dict):
            exp_raw = dict(new_exp_raw)
            exp_raw.setdefault("id", exp_id or "exp-1")
            period = exp_raw.get("period")
            if isinstance(period, str):
                exp_raw["period"] = _parse_period_text(period)
            # 只规范化这一条新经历，避免把原有资料的问题混进来
            temp_raw = {
                "basics": {"name": "占位"},
                "experiences": [exp_raw],
            }
            normalized_me, errors, _ = normalize_me(temp_raw)
            if errors:
                raise ValueError("新工作经历不合法：" + "；".join(errors))
            new_exp = normalized_me["experiences"][0]
            if new_exp["id"] in exp_ids:
                # 模型给了已存在的 id，改为引用那段经历，而不是重复创建
                exp_id = new_exp["id"]
                new_exp = None
            else:
                exp_id = new_exp["id"]
            project_raw["experience"] = exp_id
        elif exp_id:
            if exp_id not in exp_ids:
                raise ValueError(f"experience_id 不存在：{exp_id}；如需新建经历，请返回 new_experience")
            project_raw["experience"] = exp_id
        else:
            raise ValueError("工作项目需要 experience_id（已存在的经历）或 new_experience")
    else:
        project_raw.pop("experience", None)
        period = project_raw.get("period")
        if isinstance(period, str):
            project_raw["period"] = _parse_period_text(period)

    project, errors, _ = normalize_project(project_raw, "project", experience_ids=(exp_ids | ({new_exp["id"]} if new_exp else set())))
    if errors or project is None:
        raise ValueError("项目卡不合法：" + "；".join(errors))
    if project["id"] in existing_ids:
        raise ValueError(f"项目 ID 已存在：{project['id']}，请换一个 id")

    result: dict[str, Any] = {"project": project}
    if new_exp:
        result["new_experience"] = new_exp
    if kind == "work":
        result["experience_id"] = project["experience"]
    return result


def _normalize_period_token(token: str) -> str | None:
    """把 '2024.07' / '2024年7月' / '2024/7' / '2024' 规范为 YYYY-MM 或 YYYY。"""
    raw = token.strip()
    m = re.match(r"^(\d{4})(?:\s*[.\-/年]\s*(\d{1,2})\s*月?)?$", raw)
    if not m:
        return None
    year = m.group(1)
    month = m.group(2)
    if not month:
        return year
    month_num = int(month)
    if not 1 <= month_num <= 12:
        return None
    return f"{year}-{month_num:02d}"


def _parse_period_text(text: Any) -> Any:
    """把 LLM 可能给出的 '2024.07 - 至今' / '2024年7月至今' 尽量拆成 period 映射；失败则原样返回。"""
    if not isinstance(text, str):
        return text
    raw = text.strip()
    if not raw:
        return None
    date_token = r"\d{4}(?:\s*[.\-/年]\s*\d{1,2}\s*月?)?"
    present_token = r"至今|现在|目前|今|present|now"
    m = re.match(
        r"^\s*(" + date_token + r")\s*(?:–|—|-|~|～|至)\s*(" + date_token + r"|" + present_token + r")\s*$",
        raw,
        re.I,
    )
    if not m:
        return raw
    start = _normalize_period_token(m.group(1))
    if start is None:
        return raw
    end_raw = m.group(2)
    if end_raw.strip().lower() in _PRESENT_WORDS:
        return {"start": start, "end": "present"}
    end = _normalize_period_token(end_raw)
    if end is None:
        return raw
    return {"start": start, "end": end}


def candidate_skill_catalog(me: dict[str, Any], projects: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """给提示词用的技能清单；me.skills 为空时用项目 tech 汇总。"""
    catalog = [{"group": g["group"], "items": list(g["items"])} for g in me.get("skills", [])]
    if catalog:
        return catalog
    tech: list[str] = []
    for p in projects:
        for item in p.get("tech", []):
            if item not in tech:
                tech.append(item)
    return [{"group": "相关技术", "items": tech}] if tech else []
