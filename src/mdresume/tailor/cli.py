"""mdresume 的定制简历命令：connect / add / list / edit / remove / check / match / tailor / audit。"""

from __future__ import annotations

import argparse
import getpass
import os
import re
import shlex
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path
from typing import Any

from ..errors import MdResumeError
from .audit import summarize_issues
from .config import (
    DEFAULT_BASE_URL,
    ENV_API_KEY,
    config_path,
    delete_llm_config,
    load_llm_config,
    mask_key,
    read_saved_config,
    save_llm_config,
)
from .engine import extract_project_card
from .llm import LLMClient
from .pipeline import read_jd, run_audit_from_dir, run_match, run_tailor
from .project_cli import cmd_info, cmd_pack, cmd_startworkspace, cmd_unpack
from .render import render_match_markdown
from .resume_import import (
    backup_workspace_files,
    current_workspace_snapshot,
    extract_pdf_text,
    extract_resume_with_llm,
    merge_profiles,
    workspace_has_content,
)
from .schema import (
    ID_RE,
    KIND_LABELS,
    KINDS,
    OWNERSHIP_LABELS,
    OWNERSHIP_LEVELS,
    empty_me,
    format_period,
    normalize_me,
    normalize_project,
    normalize_projects,
)
from .storage import (
    Workspace,
    append_experience,
    discover_workspace,
    dump_project_card,
    dump_yaml,
    ensure_me_file,
    ensure_projects_file,
    load_me,
    load_projects,
    read_raw_yaml,
    save_me,
    save_projects,
)

EPILOG_TAILOR = """示例：
  mdresume resume.md                         渲染普通 Markdown 简历（原有用法）
  mdresume connect                           配置 OpenAI 兼容的模型接口
  mdresume add                               交互添加项目
  mdresume add notes.md                      从项目笔记提取项目卡草稿
  mdresume check                             校验 me.yaml 和 projects.yaml
  mdresume match jd.txt                      只分析 JD 并给出项目匹配和缺口
  mdresume tailor jd.txt --pages 2           生成针对性简历、PDF 与审计报告
  mdresume audit applications/某岗位-20261216  重新审计生成结果
"""


# --------------------------------------------------------------------------
# 通用小工具
# --------------------------------------------------------------------------


def _error(message: str) -> None:
    print(f"错误：{message}", file=sys.stderr)


def _parse(parser: argparse.ArgumentParser, argv: list[str]) -> tuple[argparse.Namespace | None, int]:
    try:
        return parser.parse_args(argv), 0
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return None, 0
        return None, int(code) if isinstance(code, int) else 1


def _ask(prompt: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    try:
        answer = input(f"{prompt}{suffix}: ").strip()
    except EOFError as exc:
        raise MdResumeError("需要交互输入，但标准输入已结束；可改用参数、--file 或 --yes") from exc
    return answer if answer else default


def _confirm(prompt: str, *, assume_yes: bool = False, default: bool = True) -> bool:
    if assume_yes:
        return True
    hint = "[Y/n]" if default else "[y/N]"
    try:
        answer = input(f"{prompt} {hint}: ").strip().lower()
    except EOFError as exc:
        raise MdResumeError("需要确认，但当前不是交互终端；请加 --yes 跳过确认") from exc
    if not answer:
        return default
    return answer in ("y", "yes", "是", "确认")


def _display_width(text: str) -> int:
    width = 0
    for char in text:
        width += 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
    return width


def _pad(text: str, width: int) -> str:
    return text + " " * max(0, width - _display_width(text))


def _truncate(text: str, limit: int) -> str:
    if _display_width(text) <= limit:
        return text
    out = ""
    for char in text:
        if _display_width(out + char + "…") > limit:
            break
        out += char
    return out + "…"


def _load_profile(
    *,
    require_basics: bool,
    require_projects: bool = True,
) -> tuple[Workspace, dict[str, Any], list[dict[str, Any]]]:
    workspace = discover_workspace()
    me, me_errors, _ = load_me(workspace, allow_missing=not require_basics)
    if require_basics and me_errors:
        raise MdResumeError("个人资料校验失败：\n  - " + "\n  - ".join(me_errors) + f"\n文件：{workspace.me_path}")
    projects, project_errors, _ = load_projects(workspace, me)
    if project_errors:
        raise MdResumeError("项目库校验失败：\n  - " + "\n  - ".join(project_errors) + f"\n文件：{workspace.projects_path}")
    if require_projects and not projects:
        raise MdResumeError(f"项目库为空：{workspace.projects_path}\n先运行 mdresume add 添加项目。")
    return workspace, me, projects


def _make_llm(*, required: bool = True) -> tuple[LLMClient | None, Any]:
    config = load_llm_config(required=required)
    if config is None:
        return None, None
    return LLMClient(config), config


# --------------------------------------------------------------------------
# connect
# --------------------------------------------------------------------------


def _cmd_connect(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="mdresume connect",
        description="配置并测试 OpenAI 兼容的模型接口（base_url / api_key / model）。",
    )
    parser.add_argument("--base-url", help="API 地址，例如 https://api.deepseek.com/v1")
    parser.add_argument("--api-key", help="API Key；不传则交互输入（本地模型可留空）")
    parser.add_argument("--model", help="默认模型名")
    parser.add_argument("--fast-model", help="用于 JD 分析/匹配/核查的较便宜模型（可选）")
    parser.add_argument("--check", action="store_true", help="检查当前配置并发送最小请求测试连通性")
    parser.add_argument("--reset", action="store_true", help="删除已保存的模型配置")
    parser.add_argument("--no-test", action="store_true", help="保存配置但不发送测试请求")
    args, code = _parse(parser, argv)
    if args is None:
        return code

    if args.check:
        config = load_llm_config(required=False)
        if config is None:
            _error("尚未配置模型。请先运行 mdresume connect")
            return 1
        print(f"接口：{config.base_url}")
        print(f"模型：{config.model}" + (f"（快速模型：{config.fast_model}）" if config.fast_model else ""))
        print(f"API Key：{mask_key(config.api_key)}")
        LLMClient(config, retry_delay=0.2).probe()
        print("连接测试通过。")
        return 0

    if args.reset:
        removed = delete_llm_config()
        print(f"已删除配置：{config_path()}" if removed else "没有已保存的模型配置。")
        return 0

    saved = read_saved_config()
    interactive = sys.stdin.isatty()
    env_key = os.environ.get(ENV_API_KEY, "")
    base_url = (args.base_url or "").strip()
    model = (args.model or "").strip()
    existing_key = str(saved.get("api_key", ""))

    if not base_url:
        if not interactive:
            raise MdResumeError("非交互模式请提供 --base-url（或先在终端运行 mdresume connect）")
        base_url = _ask("API Base URL", str(saved.get("base_url") or DEFAULT_BASE_URL))
    if not base_url:
        raise MdResumeError("base_url 不能为空")
    if not model:
        if not interactive:
            raise MdResumeError("非交互模式请提供 --model（或先在终端运行 mdresume connect）")
        default_model = str(saved.get("model", ""))
        while not model:
            model = _ask("模型名称（例如 gpt-4o-mini / deepseek-chat）", default_model)
            if not model:
                print("模型名称不能为空。")
    if args.model is not None and not model:
        raise MdResumeError("model 不能为空")

    key_for_save = existing_key
    if args.api_key is not None:
        key_for_save = args.api_key
    elif interactive:
        shown = existing_key or env_key
        tip = f"（{mask_key(shown)}）" if shown else "（本地模型可留空）"
        try:
            entered = getpass.getpass(f"API Key{tip}，回车保留现有，输入 - 清空: ").strip()
        except EOFError:
            entered = ""
        if entered == "-":
            key_for_save = ""
        elif entered:
            key_for_save = entered
        elif not existing_key and env_key:
            # 环境变量已提供 key 时不把环境变量里的密钥复制进配置文件
            key_for_save = ""

    fast_model = args.fast_model if args.fast_model is not None else str(saved.get("fast_model", ""))
    path = save_llm_config(base_url, key_for_save, model, fast_model)
    print(f"已保存配置：{path}（权限 600）")
    print(f"接口：{base_url}")
    print(f"模型：{model}" + (f"（快速模型：{fast_model}）" if fast_model else ""))
    print(f"API Key：{mask_key(key_for_save or env_key)}" + ("（来自环境变量）" if not key_for_save and env_key else ""))
    print("提示：环境变量 MDRESUME_LLM_BASE_URL / MDRESUME_LLM_API_KEY / MDRESUME_LLM_MODEL 会覆盖这里的配置。")
    if args.no_test:
        print("已跳过连接测试。可稍后运行 mdresume connect --check。")
        return 0
    effective = load_llm_config(required=True)
    assert effective is not None
    LLMClient(effective, retry_delay=0.2).probe()
    print("连接测试通过。")
    return 0


# --------------------------------------------------------------------------
# add
# --------------------------------------------------------------------------


def _prompt_multi(label: str, *, min_items: int = 0) -> list[str]:
    print(f"{label}（每行一条，空行结束）" + ("：" if min_items else "（可留空）："))
    items: list[str] = []
    while True:
        try:
            line = input("  > ").strip()
        except EOFError as exc:
            raise MdResumeError("输入意外结束") from exc
        if not line:
            if len(items) >= min_items:
                return items
            print(f"  至少需要 {min_items} 条。")
            continue
        items.append(line)


def _split_list(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"[,，、;；]+", text) if part.strip()]


def _choice(prompt: str, options: list[tuple[str, str]], default: str) -> str:
    if len(options) == 1:
        return options[0][0]
    print(prompt)
    for index, (value, label) in enumerate(options, 1):
        marker = "（默认）" if value == default else ""
        print(f"  {index}) {label}{marker}")
    default_index = next((str(i) for i, (v, _) in enumerate(options, 1) if v == default), "1")
    while True:
        answer = _ask("请选择", default_index)
        if answer.isdigit() and 1 <= int(answer) <= len(options):
            return options[int(answer) - 1][0]
        values = {v for v, _ in options}
        if answer in values:
            return answer
        print("无效选择，请重新输入。")


def _new_experience_interactive(existing_ids: set[str]) -> dict[str, Any]:
    while True:
        index = 1
        while f"exp-{index}" in existing_ids:
            index += 1
        exp_id = _ask("新经历 id（小写字母/数字/短横线）", f"exp-{index}").lower()
        if exp_id in existing_ids:
            print(f"经历 id 已存在：{exp_id}，请换一个。")
            continue
        if not ID_RE.match(exp_id):
            print("id 只能包含小写字母、数字和短横线，且以字母或数字开头。")
            continue
        break
    company = _ask("公司名称")
    while not company:
        company = _ask("公司名称不能为空，请重新输入")
    unit = _ask("部门 / 平台（可选）")
    role = _ask("职位")
    while not role:
        role = _ask("职位不能为空，请重新输入")
    location = _ask("地点（可选）")
    start = _ask("开始时间（YYYY-MM 或 YYYY）")
    end = _ask("结束时间（YYYY-MM，或 present 表示至今）", "present")
    raw = {
        "id": exp_id,
        "company": company,
        "role": role,
        "period": {"start": start, "end": end},
    }
    if unit:
        raw["unit"] = unit
    if location:
        raw["location"] = location
    normalized, errors, _ = normalize_me({"basics": {"name": "占位"}, "experiences": [raw]})
    if errors:
        raise MdResumeError("新工作经历不合法：" + "；".join(errors))
    return normalized["experiences"][0]


def _prompt_project_manual(
    me: dict[str, Any],
    projects: list[dict[str, Any]],
) -> dict[str, Any]:
    """交互收集一张项目卡，返回 {"project": ..., "new_experience"?: ...}。"""
    existing_ids = {p["id"] for p in projects}
    experiences = list(me.get("experiences", []))
    print("添加项目（直接回车使用括号里的默认值）")
    kind = _choice("项目类型：", [(k, KIND_LABELS[k]) for k in KINDS], "work")

    new_exp: dict[str, Any] | None = None
    if kind == "work":
        chosen_exp = ""
        if experiences:
            options = [(e["id"], f"{e['company']}｜{e.get('role', '')}｜{format_period(e.get('period'))}") for e in experiences]
            options.append(("__new__", "新建一段工作经历"))
            selected = _choice("所属工作经历：", options, options[-1][0])
            if selected != "__new__":
                chosen_exp = selected
        if not chosen_exp:
            new_exp = _new_experience_interactive({e["id"] for e in experiences})
            chosen_exp = new_exp["id"]
    else:
        chosen_exp = ""

    while True:
        index = len(projects) + 1
        default_id = "project-" + str(index)
        while default_id in existing_ids:
            index += 1
            default_id = "project-" + str(index)
        project_id = _ask("项目 ID（小写字母/数字/短横线）", default_id).lower()
        if not ID_RE.match(project_id):
            print("id 只能包含小写字母、数字和短横线，且以字母或数字开头。")
            continue
        if project_id in existing_ids:
            print(f"项目 ID 已存在：{project_id}，请换一个。")
            continue
        break

    name = _ask("项目名称")
    while not name:
        name = _ask("项目名称不能为空，请重新输入")
    ownership = _choice(
        "你的贡献级别：",
        [(level, f"{level}（{OWNERSHIP_LABELS[level]}）") for level in OWNERSHIP_LEVELS],
        "core",
    )
    summary = _ask("一句话简介")
    while not summary:
        summary = _ask("一句话简介不能为空，请重新输入")
    background = _ask("背景 / 约束（可选）")
    actions = _prompt_multi("负责的动作（至少一条）", min_items=1)
    results = _prompt_multi("结果（可选）")
    print("量化指标（每行格式：指标名 | 数值 | 范围，范围可省略；空行结束）：")
    metrics: list[dict[str, str]] = []
    while True:
        try:
            line = input("  > ").strip()
        except EOFError as exc:
            raise MdResumeError("输入意外结束") from exc
        if not line:
            break
        parts = [p.strip() for p in re.split(r"[|｜]", line)]
        if len(parts) < 2 or not parts[0] or not parts[1]:
            print("  格式应为：指标名 | 数值 | 范围")
            continue
        metric = {"label": parts[0], "value": parts[1]}
        if len(parts) > 2 and parts[2]:
            metric["scope"] = parts[2]
        metrics.append(metric)
    tech = _split_list(_ask("技术标签（逗号分隔，可选）"))
    themes = _split_list(_ask("能力 / 领域标签（逗号分隔，可选）"))

    raw: dict[str, Any] = {
        "id": project_id,
        "name": name,
        "kind": kind,
        "ownership": ownership,
        "summary": summary,
        "actions": actions,
        "results": results,
        "metrics": metrics,
        "tech": tech,
        "themes": themes,
    }
    if chosen_exp:
        raw["experience"] = chosen_exp
    if background:
        raw["background"] = background
    if kind != "work":
        while True:
            start = _ask("项目开始时间（YYYY-MM 或 YYYY）")
            end = _ask("项目结束时间（YYYY-MM，或 present 表示至今）", "present")
            raw["period"] = {"start": start, "end": end}
            normalized, errors, _ = normalize_project(raw, "project", experience_ids=None)
            if normalized is not None and not errors:
                break
            # 只有时间问题才重问；其他错误直接抛出
            period_errors = [e for e in errors if ".period" in e]
            if not period_errors:
                raise MdResumeError("项目卡不合法：" + "；".join(errors))
            print("时间格式有误：" + "；".join(period_errors))

    exp_ids = {e["id"] for e in experiences}
    if new_exp:
        exp_ids.add(new_exp["id"])
    project, errors, _ = normalize_project(raw, "project", experience_ids=exp_ids)
    if errors or project is None:
        raise MdResumeError("项目卡不合法：" + "；".join(errors))
    result: dict[str, Any] = {"project": project}
    if new_exp:
        result["new_experience"] = new_exp
    return result


def _save_addition(
    workspace: Workspace,
    projects: list[dict[str, Any]],
    additions: list[dict[str, Any]],
    *,
    assume_yes: bool,
) -> int:
    """预览、确认并写入 projects.yaml（以及可能的新经历）。"""
    for addition in additions:
        project = addition["project"]
        print()
        print(dump_project_card(project).rstrip())
        if addition.get("new_experience"):
            print("\n# 同时新增工作经历：")
            print(dump_yaml({"experiences": [addition["new_experience"]]}).rstrip())
    print()
    if not _confirm(f"保存以上内容到 {workspace.projects_path}？", assume_yes=assume_yes, default=True):
        print("已取消，未写入。")
        return 0
    for addition in additions:
        if addition.get("new_experience"):
            append_experience(workspace, addition["new_experience"])
    merged = list(projects) + [addition["project"] for addition in additions]
    save_projects(workspace, merged)
    print(f"已保存 {len(additions)} 个项目：{workspace.projects_path}")
    print("下一步：mdresume list 查看项目库，或 mdresume check 校验。")
    return 0


def _cmd_add(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="mdresume add",
        description="添加项目：不带参数进入交互填写；传笔记文件则用模型提取草稿；--file 导入项目卡 YAML。",
    )
    parser.add_argument("notes", nargs="?", help="项目笔记文件（'-' 表示标准输入）；不传则交互填写")
    parser.add_argument("--file", dest="card_file", help="导入一张或多张项目卡 YAML")
    parser.add_argument("--yes", "-y", action="store_true", help="跳过保存前确认")
    args, code = _parse(parser, argv)
    if args is None:
        return code
    if args.notes and args.card_file:
        raise MdResumeError("notes 和 --file 不能同时使用")

    workspace = discover_workspace()
    me, _, _ = load_me(workspace, allow_missing=True)
    existing_projects, project_errors, _ = load_projects(workspace, me, allow_missing=True)
    if project_errors:
        raise MdResumeError("现有项目库存在问题，请先运行 mdresume check 修复：\n  - " + "\n  - ".join(project_errors))
    existing_ids = {p["id"] for p in existing_projects}

    if args.card_file:
        path = Path(args.card_file).expanduser()
        if not path.exists() or not path.is_file():
            raise MdResumeError(f"找不到项目卡文件：{path}")
        raw = read_raw_yaml(path)
        if raw is None:
            raise MdResumeError(f"项目卡文件为空：{path}")
        if isinstance(raw, dict) and "projects" in raw:
            raw_items: Any = raw["projects"]
        elif isinstance(raw, dict) and "project" in raw and isinstance(raw["project"], dict):
            raw_items = [raw["project"]]
        elif isinstance(raw, list):
            raw_items = raw
        elif isinstance(raw, dict):
            raw_items = [raw]
        else:
            raise MdResumeError("项目卡 YAML 应为单张卡片、卡片列表，或 {projects: [...]}")
        normalized, errors, _ = normalize_projects(raw_items, me.get("experiences", []))
        if errors:
            raise MdResumeError("项目卡校验失败：\n  - " + "\n  - ".join(errors))
        additions = []
        for project in normalized:
            if project["id"] in existing_ids:
                raise MdResumeError(f"项目 ID 已存在：{project['id']}")
            additions.append({"project": project})
        return _save_addition(workspace, existing_projects, additions, assume_yes=args.yes)

    if args.notes:
        if args.notes == "-":
            notes = sys.stdin.read().strip()
        else:
            notes_path = Path(args.notes).expanduser()
            if not notes_path.exists() or not notes_path.is_file():
                raise MdResumeError(f"找不到笔记文件：{notes_path}")
            notes = notes_path.read_text(encoding="utf-8-sig").strip()
        if not notes:
            raise MdResumeError("项目笔记为空")
        llm, _ = _make_llm(required=True)
        assert llm is not None
        print("正在用模型把笔记整理成项目卡草稿…")
        try:
            addition = extract_project_card(llm, notes=notes, me=me, projects=existing_projects)
        except ValueError as exc:
            raise MdResumeError(f"项目卡草稿不合法：{exc}") from exc
        # 防止新经历 id 与已有项目冲突等边界：再次确认项目 id 唯一
        if addition["project"]["id"] in existing_ids:
            raise MdResumeError(f"项目 ID 已存在：{addition['project']['id']}")
        return _save_addition(workspace, existing_projects, [addition], assume_yes=args.yes)

    if not sys.stdin.isatty():
        raise MdResumeError("当前不是交互终端：请传入笔记文件、使用 --file 导入 YAML，或在终端里运行 mdresume add")
    addition = _prompt_project_manual(me, existing_projects)
    return _save_addition(workspace, existing_projects, [addition], assume_yes=args.yes)


# --------------------------------------------------------------------------
# import：从已有简历 PDF 提取资料
# --------------------------------------------------------------------------


def _cmd_import(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="mdresume import",
        description="从已有简历 PDF 提取文本，用模型整理成 me.yaml + projects.yaml，并录入当前工程。",
    )
    parser.add_argument("pdf", help="已有简历 PDF 文件路径")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--merge", action="store_true", help="合并进当前工程（默认）：保留已有非空字段，追加不重复的条目")
    mode.add_argument("--replace", action="store_true", help="用提取结果覆盖 me.yaml / projects.yaml（覆盖前自动备份）")
    parser.add_argument("--yes", "-y", action="store_true", help="跳过保存前确认")
    args, code = _parse(parser, argv)
    if args is None:
        return code

    workspace = discover_workspace()
    replace = bool(args.replace)
    cur_me, cur_projects, me_errors, project_errors = current_workspace_snapshot(workspace)
    has_content = workspace_has_content(workspace)
    if not replace and has_content and (me_errors or project_errors):
        raise MdResumeError(
            "当前工程资料存在问题，无法安全合并。\n"
            "  先运行 mdresume check 修复；或加 --replace 覆盖现有 me.yaml / projects.yaml（覆盖前会自动备份）。"
        )

    llm, _ = _make_llm(required=True)
    assert llm is not None
    text = extract_pdf_text(args.pdf)
    print(f"已从简历 PDF 提取 {len(text)} 个字符，正在用模型整理成个人资料与项目卡…")
    imported = extract_resume_with_llm(llm, text)
    imported_me = imported["me"]
    imported_projects = imported["projects"]

    if replace:
        new_me, new_projects, stats = imported_me, imported_projects, None
    else:
        new_me, new_projects, stats = merge_profiles(cur_me, cur_projects, imported_me, imported_projects)

    print()
    print("提取结果预览：" + ("覆盖写入当前工程" if replace else "合并进当前工程"))
    print(f"  写入后姓名：{new_me['basics']['name']}")
    print(
        "  PDF 中提取到："
        f"教育背景 {len(imported_me['education'])} 条，"
        f"工作经历 {len(imported_me['experiences'])} 段，"
        f"技能 {len(imported_me['skills'])} 组，"
        f"项目 {len(imported_projects)} 张，"
        f"荣誉 {len(imported_me['honors'])} 条"
    )
    if stats is not None:
        skipped_exp = stats["experiences_skipped"]
        skipped_proj = stats["projects_skipped"]
        print(
            f"  合并统计：新增经历 {stats['experiences_added']} 段、项目 {stats['projects_added']} 张、"
            f"教育 {stats['education_added']} 条、技能条目 {stats['skills_added']} 个"
            + (f"；跳过重复经历 {skipped_exp} 段、重复项目 {skipped_proj} 张" if (skipped_exp or skipped_proj) else "")
        )
    if imported_projects:
        existing_ids = {p["id"] for p in cur_projects} if not replace else set()
        print("  PDF 中提取到的项目：")
        for project in imported_projects:
            mark = "（ID 已存在，跳过）" if project["id"] in existing_ids else ""
            print(
                f"    - {project['id']}  {project['name']}"
                f"（{KIND_LABELS.get(project['kind'], project['kind'])} / "
                f"{OWNERSHIP_LABELS.get(project['ownership'], project['ownership'])}）{mark}"
            )
    else:
        print("  PDF 中没有提取到项目卡，可稍后用 mdresume add 手动补充。")
    imported_warnings = imported.get("warnings") or []
    if imported_warnings:
        print("  提取提示：")
        for warning in imported_warnings[:10]:
            print(f"    - {warning}")
    if not replace and has_content:
        print("  合并模式不会覆盖已有非空字段；如需完全按 PDF 重写，请使用 --replace。")
    print()

    confirm_label = "覆盖写入 me.yaml 和 projects.yaml（会先备份原文件）" if replace else "把以上内容合并写入当前工程"
    if not _confirm(f"{confirm_label}？", assume_yes=args.yes, default=not replace):
        print("已取消，未写入任何文件。")
        return 0
    backups = backup_workspace_files(workspace)
    if backups:
        print("已备份原文件：")
        for backup in backups:
            print(f"  {backup}")
    save_me(workspace, new_me)
    save_projects(workspace, new_projects)
    workspace.applications_dir.mkdir(exist_ok=True)
    print(f"已写入个人资料：{workspace.me_path}")
    print(f"已写入项目库：{workspace.projects_path}（当前 {len(new_projects)} 张项目卡）")
    print("下一步：")
    print("  mdresume check        # 校验提取结果")
    print("  mdresume list         # 查看项目库")
    print("  mdresume edit me      # 按需校对模型推断的贡献级别、时间等字段")
    return 0


# --------------------------------------------------------------------------
# list / edit / remove / check
# --------------------------------------------------------------------------


def _cmd_list(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="mdresume list", description="查看项目库中的项目。")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args, code = _parse(parser, argv)
    if args is None:
        return code
    workspace = discover_workspace()
    me, _, _ = load_me(workspace, allow_missing=True)
    projects, errors, _ = load_projects(workspace, me, allow_missing=True)
    if errors:
        raise MdResumeError("项目库校验失败，请先运行 mdresume check：\n  - " + "\n  - ".join(errors))
    if args.json:
        import json

        print(json.dumps(projects, ensure_ascii=False, indent=2))
        return 0
    if not projects:
        print(f"项目库为空（{workspace.projects_path}）。运行 mdresume add 添加第一个项目。")
        return 0
    exp_map = {e["id"]: e for e in me.get("experiences", [])}
    rows = []
    for p in projects:
        if p["kind"] == "work":
            exp = exp_map.get(p.get("experience", ""), {})
            context = exp.get("company", p.get("experience", ""))
        else:
            context = KIND_LABELS.get(p["kind"], p["kind"])
        tags = "、".join(p.get("themes", []) or p.get("tech", []))
        rows.append(
            [
                p["id"],
                p["name"],
                f"{KIND_LABELS.get(p['kind'], p['kind'])} / {OWNERSHIP_LABELS.get(p['ownership'], p['ownership'])}",
                context,
                tags or "—",
            ]
        )
    headers = ["ID", "项目", "类型 / 贡献", "公司 / 类别", "主题 / 技术"]
    widths = [max(_display_width(headers[i]), *(_display_width(row[i]) for row in rows)) for i in range(len(headers))]
    print("  ".join(_pad(headers[i], widths[i]) for i in range(len(headers))).rstrip())
    print("  ".join("-" * w for w in widths))
    for row in rows:
        print("  ".join(_pad(row[i], widths[i]) for i in range(len(headers))).rstrip())
    print(f"\n共 {len(projects)} 个项目；工作目录：{workspace.root}")
    return 0


def _open_editor(path: Path) -> int:
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR")
    if not editor:
        editor = next((name for name in ("nano", "vim", "vi", "notepad") if shutil.which(name)), "")
    if not editor:
        raise MdResumeError(f"找不到编辑器，请设置 EDITOR 环境变量，或直接编辑：{path}")
    if os.name == "nt":
        cmd = [editor, str(path)]
    else:
        cmd = shlex.split(editor) + [str(path)]
    try:
        return subprocess.call(cmd)
    except OSError as exc:
        raise MdResumeError(f"无法启动编辑器 {editor}：{exc}") from exc


def _cmd_edit(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="mdresume edit",
        description="用编辑器打开项目库；`mdresume edit me` 编辑个人资料；`mdresume edit <项目ID>` 打开所在文件。",
    )
    parser.add_argument("target", nargs="?", help="me 或项目 ID；不传则打开 projects.yaml")
    args, code = _parse(parser, argv)
    if args is None:
        return code
    workspace = discover_workspace()
    target = args.target
    if target == "me":
        path = ensure_me_file(workspace)
        print(f"正在编辑个人资料：{path}")
    else:
        path = ensure_projects_file(workspace)
        if target is not None:
            me, _, _ = load_me(workspace, allow_missing=True)
            projects, errors, _ = load_projects(workspace, me, allow_missing=True)
            if errors:
                print("项目库当前存在校验问题，直接打开文件供修复：" + "；".join(errors[:3]))
            elif target not in {p["id"] for p in projects}:
                raise MdResumeError(f"找不到项目：{target}")
            else:
                print(f"正在编辑项目库（已找到项目 {target}；按字段修改可先 remove 再 add，或直接改 YAML）：")
        print(f"正在编辑项目库：{path}")
    _open_editor(path)
    # 编辑后立即校验一次
    me, me_errors, me_warnings = load_me(workspace) if target == "me" or workspace.me_path.exists() else (empty_me(), [], [])
    projects, project_errors, project_warnings = load_projects(workspace, me, allow_missing=True)
    errors = me_errors + project_errors
    warnings = me_warnings + project_warnings
    if errors or warnings:
        for err in errors:
            print(f"[错误] {err}")
        for warn in warnings:
            print(f"[警告] {warn}")
    if errors:
        return 1
    print(f"校验通过：{len(projects)} 个项目" + (f"，{len(me.get('experiences', []))} 段经历" if me.get("experiences") else ""))
    return 0


def _cmd_remove(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="mdresume remove", description="从项目库删除一个项目。")
    parser.add_argument("project_id", help="要删除的项目 id")
    parser.add_argument("--yes", "-y", action="store_true", help="跳过确认")
    args, code = _parse(parser, argv)
    if args is None:
        return code
    workspace = discover_workspace()
    me, _, _ = load_me(workspace, allow_missing=True)
    projects, errors, _ = load_projects(workspace, me, allow_missing=True)
    if errors:
        raise MdResumeError("项目库校验失败，请先修复：\n  - " + "\n  - ".join(errors))
    target = next((p for p in projects if p["id"] == args.project_id), None)
    if target is None:
        available = "、".join(p["id"] for p in projects) or "无"
        raise MdResumeError(f"找不到项目：{args.project_id}（现有：{available}）")
    if not _confirm(f"确认删除项目「{target['name']}」（{target['id']}）？", assume_yes=args.yes, default=False):
        print("已取消。")
        return 0
    save_projects(workspace, [p for p in projects if p["id"] != args.project_id])
    print(f"已删除项目：{args.project_id}（{workspace.projects_path}）")
    return 0


def _cmd_check(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="mdresume check", description="校验 me.yaml 和 projects.yaml 的字段、引用和标签。")
    args, code = _parse(parser, argv)
    if args is None:
        return code
    workspace = discover_workspace()
    me, me_errors, me_warnings = load_me(workspace)
    projects, project_errors, project_warnings = load_projects(workspace, me)
    errors = me_errors + project_errors
    warnings = me_warnings + project_warnings
    print(f"工作目录：{workspace.root}")
    print(f"个人资料：{workspace.me_path}")
    print(f"项目库：{workspace.projects_path}")
    print(f"解析结果：{len(me.get('experiences', []))} 段工作经历，{len(projects)} 个项目")
    for warning in warnings:
        print(f"[警告] {warning}")
    for error in errors:
        print(f"[错误] {error}")
    if errors:
        print(f"校验未通过：{len(errors)} 个错误，{len(warnings)} 个警告")
        return 1
    print(f"校验通过：0 个错误，{len(warnings)} 个警告")
    return 0


# --------------------------------------------------------------------------
# match / tailor / audit
# --------------------------------------------------------------------------


def _cmd_match(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="mdresume match",
        description="只分析 JD 并与项目库匹配，输出需求表、匹配矩阵、项目排序和缺口；不生成简历。",
    )
    parser.add_argument("jd", help="JD 文件路径（'-' 表示标准输入）")
    parser.add_argument("-o", "--output", help="把报告保存为 Markdown 文件或目录（默认只打印）")
    args, code = _parse(parser, argv)
    if args is None:
        return code
    jd_text = read_jd(args.jd)
    _, me, projects = _load_profile(require_basics=False)
    llm, _ = _make_llm(required=True)
    assert llm is not None
    print("正在分析 JD 并匹配项目…", file=sys.stderr)
    analysis, match = run_match(llm, me, projects, jd_text)
    report = render_match_markdown(analysis, match, projects)
    if not args.output:
        print(report, end="")
        return 0
    if args.output == "-":
        print(report, end="")
        return 0
    out = Path(args.output).expanduser()
    if out.exists() and out.is_dir() or out.suffix.lower() != ".md":
        out = out / "match.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report, encoding="utf-8")
    print(f"匹配报告已保存：{out}")
    return 0


def _print_audit_summary(audit: dict[str, Any], out_dir: Path) -> None:
    issues = audit.get("issues", [])
    counts = summarize_issues(issues)
    for issue in issues:
        level = "错误" if issue.get("severity") == "error" else "警告"
        where = f"（{issue['item']}）" if issue.get("item") else ""
        print(f"[{level}] {where} {issue.get('message', '')}")
    semantic = audit.get("semantic", {})
    if semantic.get("checked"):
        print("语义核查：已完成")
    elif semantic.get("skipped_reason"):
        print(f"语义核查：未执行（{semantic['skipped_reason']}）")
    print(f"审计结果：{counts['errors']} 个错误，{counts['warnings']} 个警告。报告：{out_dir / 'audit.md'}")


def _cmd_tailor(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="mdresume tailor",
        description="根据 JD 从项目库选材、改写并生成针对性的 Markdown、PDF 和审计报告。",
    )
    parser.add_argument("jd", help="JD 文件路径（'-' 表示标准输入）")
    parser.add_argument("--pages", type=int, choices=(1, 2), default=2, help="目标页数（1 或 2，默认 2）")
    parser.add_argument("--out", metavar="DIR", help="输出目录（默认 applications/<公司或岗位>-<日期>/）")
    parser.add_argument("--review", action="store_true", help="在生成草稿前展示匹配结果并等待确认")
    parser.add_argument("--no-pdf", action="store_true", help="只生成 Markdown 和分析/审计文件，不渲染 PDF")
    parser.add_argument("--html", action="store_true", help="同时保留 resume.html")
    parser.add_argument("--theme", choices=("default", "mono", "serif", "compact"), default="default", help="PDF 主题")
    parser.add_argument("--css", metavar="FILE", help="追加自定义 CSS 文件")
    parser.add_argument("--backend", choices=("auto", "chrome", "weasyprint"), default="auto", help="PDF 渲染后端")
    parser.add_argument("--browser", metavar="PATH", help="指定 Chrome / Chromium / Edge 路径")
    args, code = _parse(parser, argv)
    if args is None:
        return code
    if args.css and not Path(args.css).expanduser().is_file():
        raise MdResumeError(f"找不到 CSS 文件：{Path(args.css).expanduser()}")

    workspace, me, projects = _load_profile(require_basics=True)
    jd_text = read_jd(args.jd)
    llm, _ = _make_llm(required=True)
    assert llm is not None

    def review_callback(analysis: dict[str, Any], match: dict[str, Any]) -> bool:
        print()
        print(render_match_markdown(analysis, match, projects), end="")
        print()
        return _confirm("按以上匹配结果生成针对性简历？", default=False)

    if args.review and not sys.stdin.isatty():
        raise MdResumeError("--review 需要在交互终端中确认；非交互环境请去掉 --review")
    print("正在分析 JD、匹配项目、生成草稿并审计（共 4 步）…", file=sys.stderr)
    result = run_tailor(
        llm=llm,
        workspace=workspace,
        me=me,
        projects=projects,
        jd_text=jd_text,
        pages=args.pages,
        out_dir=args.out,
        render_pdf=not args.no_pdf,
        theme=args.theme,
        backend=args.backend,
        browser=args.browser,
        css=args.css,
        keep_html=args.html,
        review_callback=review_callback if args.review else None,
    )
    if result.get("cancelled"):
        print("已取消，没有生成文件。")
        return 0
    out_dir: Path = result["out_dir"]
    print(f"输出目录：{out_dir}")
    print(f"简历 Markdown：{out_dir / 'resume.md'}")
    if result.get("pdf_path"):
        pages_note = f"，共 {result['page_count']} 页" if result.get("page_count") else ""
        print(f"PDF：{result['pdf_path']}{pages_note}")
    print(f"匹配报告：{out_dir / 'match.md'}")
    print()
    _print_audit_summary(result["audit"], out_dir)
    return 1 if result["audit"]["summary"]["errors"] else 0


def _cmd_audit(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="mdresume audit",
        description="对 mdresume tailor 生成的目录重新做事实审计；默认同时做本地校验和语义核查。",
    )
    parser.add_argument("path", help="tailor 生成的申请目录（包含 draft.json / profile.snapshot.json）")
    parser.add_argument("--no-llm", action="store_true", help="只做本地确定性校验，不调用模型")
    args, code = _parse(parser, argv)
    if args is None:
        return code
    llm = None
    if not args.no_llm:
        config = load_llm_config(required=False)
        if config is not None:
            llm = LLMClient(config)
    result = run_audit_from_dir(args.path, llm=llm, semantic=not args.no_llm)
    out_dir: Path = result["out_dir"]
    print(f"审计目录：{out_dir}")
    _print_audit_summary(result["audit"], out_dir)
    return 1 if result["audit"]["summary"]["errors"] else 0


# --------------------------------------------------------------------------
# 分发
# --------------------------------------------------------------------------

_HANDLERS = {
    "startworkspace": cmd_startworkspace,
    "connect": _cmd_connect,
    "import": _cmd_import,
    "add": _cmd_add,
    "list": _cmd_list,
    "edit": _cmd_edit,
    "remove": _cmd_remove,
    "check": _cmd_check,
    "match": _cmd_match,
    "tailor": _cmd_tailor,
    "audit": _cmd_audit,
    "pack": cmd_pack,
    "unpack": cmd_unpack,
    "info": cmd_info,
}


def dispatch(command: str, argv: list[str]) -> int:
    handler = _HANDLERS.get(command)
    if handler is None:
        _error(f"未知命令：{command}")
        return 2
    try:
        return handler(argv)
    except MdResumeError as exc:
        _error(str(exc))
        return 1
    except KeyboardInterrupt:
        print("\n已取消。", file=sys.stderr)
        return 130
