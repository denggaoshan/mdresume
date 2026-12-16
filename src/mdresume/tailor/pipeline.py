"""从 JD 到定制简历的完整流程编排与落盘。"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from ..api import generate
from ..errors import MdResumeError
from .audit import (
    build_claim_items,
    merge_semantic_verdicts,
    render_audit_markdown,
    run_deterministic_audit,
    summarize_issues,
)
from .engine import analyze_jd, draft_resume, match_projects, semantic_audit
from .llm import LLMError
from .render import render_match_markdown, render_resume_markdown
from .schema import PAGE_BULLET_BUDGET
from .storage import Workspace, slugify, unique_directory

ReviewCallback = Callable[[dict[str, Any], dict[str, Any]], bool]


def read_jd(path: str) -> str:
    """读取 JD 文件；传 '-' 从标准输入读取。"""
    import sys

    if path == "-":
        text = sys.stdin.read()
    else:
        jd_path = Path(path).expanduser()
        if not jd_path.exists():
            raise MdResumeError(f"找不到 JD 文件：{jd_path}")
        if not jd_path.is_file():
            raise MdResumeError(f"JD 路径不是文件：{jd_path}")
        try:
            text = jd_path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError as exc:
            raise MdResumeError(f"无法以 UTF-8 读取 JD 文件：{jd_path}") from exc
        except OSError as exc:
            raise MdResumeError(f"读取 JD 文件失败：{jd_path}：{exc}") from exc
    if not text.strip():
        raise MdResumeError("JD 内容为空")
    return text.strip()


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise MdResumeError(f"缺少文件：{path}") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise MdResumeError(f"读取 JSON 失败：{path}：{exc}") from exc


def pdf_page_count(pdf_path: Path) -> int | None:
    """尽量获取 PDF 页数：优先 pdfinfo，失败时退回简单统计 PDF 页面对象。"""
    pdfinfo = shutil.which("pdfinfo")
    if pdfinfo:
        try:
            proc = subprocess.run([pdfinfo, str(pdf_path)], capture_output=True, text=True, timeout=15)
            if proc.returncode == 0:
                match = re.search(r"^Pages:\s+(\d+)", proc.stdout, flags=re.M)
                if match:
                    return int(match.group(1))
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        data = pdf_path.read_bytes()
    except OSError:
        return None
    count = len(re.findall(rb"/Type\s*/Page\b", data))
    return count or None


def page_overflow_issue(pdf_path: Path | None, target_pages: int | None) -> tuple[int | None, dict[str, Any] | None]:
    if pdf_path is None or not pdf_path.is_file() or not target_pages:
        return None, None
    count = pdf_page_count(pdf_path)
    if count is not None and count > target_pages:
        issue = {
            "severity": "warning",
            "code": "page_overflow",
            "message": f"PDF 实际 {count} 页，超过目标 {target_pages} 页；可删减要点、换 --theme compact 或调整页边距",
        }
        return count, issue
    return count, None


def application_stem(analysis: dict[str, Any], when: datetime | None = None) -> str:
    when = when or datetime.now()
    parts = [analysis.get("company", ""), analysis.get("role_title", "")]
    label = "-".join(part for part in parts if part) or "jd"
    return f"{slugify(label, fallback='jd')[:64]}-{when.strftime('%Y%m%d')}"


def _semantic_check(
    llm: Any,
    items: list[dict[str, Any]],
    *,
    semantic: bool,
    semantic_skip_reason: str | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """运行（或跳过）语义核查，返回 (semantic 状态, 新增 issues)。"""
    if not semantic:
        return {"checked": False, "skipped_reason": semantic_skip_reason or "已关闭语义核查", "verdicts": []}, []
    if llm is None:
        return {"checked": False, "skipped_reason": semantic_skip_reason or "未配置模型，仅完成本地校验", "verdicts": []}, []
    try:
        verdicts = semantic_audit(llm, items)
    except LLMError as exc:
        return (
            {"checked": False, "skipped_reason": f"语义核查调用失败：{exc}", "verdicts": []},
            [{"severity": "warning", "code": "semantic_failed", "message": f"语义核查调用失败，仅完成本地校验：{exc}"}],
        )
    issues = merge_semantic_verdicts(items, verdicts)
    return {"checked": True, "verdicts": verdicts}, issues


def _audit_bundle(
    *,
    me: dict[str, Any],
    projects: list[dict[str, Any]],
    draft: dict[str, Any],
    analysis: dict[str, Any] | None,
    match: dict[str, Any] | None,
    llm: Any,
    semantic: bool,
    semantic_skip_reason: str | None,
    page_count: int | None,
    target_pages: int | None,
) -> dict[str, Any]:
    items = build_claim_items(me, projects, draft)
    issues = run_deterministic_audit(me, projects, draft)
    semantic_state, semantic_issues = _semantic_check(
        llm, items, semantic=semantic, semantic_skip_reason=semantic_skip_reason
    )
    issues.extend(semantic_issues)
    if target_pages and page_count and page_count > target_pages:
        issues.append(
            {
                "severity": "warning",
                "code": "page_overflow",
                "message": f"PDF 实际 {page_count} 页，超过目标 {target_pages} 页；可删减要点、换 --theme compact 或调整页边距",
            }
        )
    audit = {
        "issues": issues,
        "items": items,
        "semantic": semantic_state,
        "summary": summarize_issues(issues),
        "page_count": page_count,
        "target_pages": target_pages,
    }
    audit["report_markdown"] = render_audit_markdown(
        {**audit, "_projects": projects},
        analysis=analysis,
        match=match,
    )
    return audit


def _write_audit(out_dir: Path, audit: dict[str, Any]) -> None:
    report = audit.pop("report_markdown", "")
    write_json(out_dir / "audit.json", audit)
    (out_dir / "audit.md").write_text(report, encoding="utf-8")


def run_match(
    llm: Any,
    me: dict[str, Any],
    projects: list[dict[str, Any]],
    jd_text: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    analysis = analyze_jd(llm, jd_text)
    match = match_projects(llm, analysis, me, projects)
    return analysis, match


def run_tailor(
    *,
    llm: Any,
    workspace: Workspace,
    me: dict[str, Any],
    projects: list[dict[str, Any]],
    jd_text: str,
    pages: int = 2,
    out_dir: str | Path | None = None,
    render_pdf: bool = True,
    theme: str = "default",
    backend: str = "auto",
    browser: str | None = None,
    css: str | None = None,
    keep_html: bool = False,
    review_callback: ReviewCallback | None = None,
    semantic: bool = True,
) -> dict[str, Any]:
    """执行完整流程并落盘。返回结果摘要；review_callback 返回 False 时中止且不创建目录。"""
    if pages not in PAGE_BULLET_BUDGET:
        raise MdResumeError("页数目前只支持 1 或 2")

    analysis = analyze_jd(llm, jd_text)
    match = match_projects(llm, analysis, me, projects)
    match_markdown = render_match_markdown(analysis, match, projects)
    if review_callback is not None and not review_callback(analysis, match):
        return {"cancelled": True}

    draft = draft_resume(llm, me=me, projects=projects, analysis=analysis, match=match, pages=pages)
    resume_markdown = render_resume_markdown(me, projects, draft)

    now = datetime.now()
    if out_dir is None:
        target_dir = unique_directory(workspace.applications_dir, application_stem(analysis, now))
    else:
        target_dir = Path(out_dir).expanduser()
    target_dir.mkdir(parents=True, exist_ok=True)

    # 输入与中间结果（快照保证 audit 可以离线复现）
    (target_dir / "jd.txt").write_text(jd_text, encoding="utf-8")
    write_json(target_dir / "profile.snapshot.json", {"me": me, "projects": projects})
    write_json(target_dir / "jd_analysis.json", analysis)
    write_json(target_dir / "match.json", match)
    (target_dir / "match.md").write_text(match_markdown, encoding="utf-8")
    write_json(target_dir / "draft.json", draft)
    resume_md_path = target_dir / "resume.md"
    resume_md_path.write_text(resume_markdown, encoding="utf-8")

    state: dict[str, Any] = {
        "created_at": now.isoformat(timespec="seconds"),
        "target_pages": pages,
        "theme": theme,
        "pdf": False,
        "page_count": None,
    }
    write_json(target_dir / "state.json", state)

    pdf_path: Path | None = None
    if render_pdf:
        pdf_path = generate(
            resume_md_path,
            target_dir / "resume.pdf",
            html_path=str(target_dir / "resume.html") if keep_html else None,
            css=css,
            theme=theme,
            backend=backend,
            browser=browser,
        )
        page_count, _ = page_overflow_issue(pdf_path, pages)
        state["pdf"] = True
        state["page_count"] = page_count
        if keep_html:
            state["html"] = True
        write_json(target_dir / "state.json", state)
    else:
        page_count = None

    audit = _audit_bundle(
        me=me,
        projects=projects,
        draft=draft,
        analysis=analysis,
        match=match,
        llm=llm if semantic else None,
        semantic=semantic,
        semantic_skip_reason=None if semantic else "已关闭语义核查",
        page_count=page_count,
        target_pages=pages,
    )
    _write_audit(target_dir, audit)
    return {
        "cancelled": False,
        "out_dir": target_dir,
        "pdf_path": pdf_path,
        "resume_md": resume_md_path,
        "analysis": analysis,
        "match": match,
        "draft": draft,
        "audit": audit,
        "page_count": page_count,
    }


def run_audit_from_dir(
    out_dir: str | Path,
    *,
    llm: Any = None,
    semantic: bool = True,
) -> dict[str, Any]:
    """对已经生成的申请目录重新做审计（不重新调用生成模型，语义核查可选）。"""
    target = Path(out_dir).expanduser()
    if not target.exists() or not target.is_dir():
        raise MdResumeError(f"找不到申请目录：{target}")
    snapshot = read_json(target / "profile.snapshot.json")
    if not isinstance(snapshot, dict) or "me" not in snapshot or "projects" not in snapshot:
        raise MdResumeError(f"profile.snapshot.json 缺少 me / projects：{target}")
    me = snapshot["me"]
    projects = snapshot["projects"]
    draft = read_json(target / "draft.json")
    state_path = target / "state.json"
    state = read_json(state_path) if state_path.exists() else {}
    analysis = read_json(target / "jd_analysis.json") if (target / "jd_analysis.json").exists() else None
    match = read_json(target / "match.json") if (target / "match.json").exists() else None
    target_pages = state.get("target_pages") if isinstance(state, dict) else None

    pdf_path = target / "resume.pdf"
    page_count = None
    if pdf_path.is_file():
        page_count = pdf_page_count(pdf_path)

    if not semantic:
        skip_reason = "已关闭语义核查（--no-llm）"
    elif llm is None:
        skip_reason = "未配置模型，仅完成本地校验（运行 mdresume connect 后可做语义核查）"
    else:
        skip_reason = None

    audit = _audit_bundle(
        me=me,
        projects=projects,
        draft=draft,
        analysis=analysis,
        match=match,
        llm=llm,
        semantic=semantic and llm is not None,
        semantic_skip_reason=skip_reason,
        page_count=page_count,
        target_pages=target_pages if isinstance(target_pages, int) else None,
    )
    _write_audit(target, audit)
    return {"out_dir": target, "audit": audit, "page_count": page_count}
