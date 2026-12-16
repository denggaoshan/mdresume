"""定制简历功能（项目库 / 匹配 / 生成 / 审计 / CLI）测试。

依赖可选 extra：pip install -e ".[tailor]"。需要 PyYAML。
"""

from __future__ import annotations

import contextlib
import copy
import importlib.util
import io
import json
import os
import stat
import sys
import tempfile
import threading
import unittest
import zipfile
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from mdresume import MdResumeError, render_html
from mdresume.cli import main

try:
    import yaml  # noqa: F401

    HAS_YAML = True
except ImportError:  # pragma: no cover
    HAS_YAML = False

if HAS_YAML:
    from unittest.mock import patch

    from mdresume.tailor import resume_import as resume_import_mod
    from mdresume.tailor.audit import (
        build_claim_items,
        extract_quantities,
        extract_tech_tokens,
        merge_semantic_verdicts,
        render_audit_markdown,
        run_deterministic_audit,
        summarize_issues,
    )
    from mdresume.tailor.config import (
        ENV_API_KEY,
        ENV_BASE_URL,
        ENV_MODEL,
        LLMConfig,
        chat_completions_url,
        delete_llm_config,
        load_llm_config,
        mask_key,
        save_llm_config,
    )
    from mdresume.tailor.llm import LLMClient, LLMError, parse_json_response
    from mdresume.tailor.pipeline import (
        application_stem,
        pdf_page_count,
        run_audit_from_dir,
        run_tailor,
    )
    from mdresume.tailor.project import (
        MANIFEST_NAME,
        WORKSPACE_FORMAT,
        WORKSPACE_FORMAT_VERSION,
        collect_workspace_info,
        create_workspace,
        default_archive_name,
        inspect_archive,
        pack_workspace,
        resolve_pack_output,
        unpack_workspace,
    )
    from mdresume.tailor.resume_import import (
        _extract_with_pdftotext,
        _extract_with_pypdf,
        backup_workspace_files,
        extract_pdf_text,
        merge_profiles,
        validate_imported_resume,
        workspace_has_content,
    )
    from mdresume.tailor.render import render_match_markdown, render_resume_markdown
    from mdresume.tailor.schema import (
        SchemaError,
        _parse_period_text,
        candidate_skill_catalog,
        empty_me,
        format_period,
        normalize_me,
        normalize_project,
        normalize_projects,
        validate_draft,
        validate_extracted_project,
        validate_jd_analysis,
        validate_match,
    )
    from mdresume.tailor.storage import (
        Workspace,
        append_experience,
        discover_workspace,
        load_me,
        load_projects,
        read_workspace_manifest,
        save_me,
        save_projects,
        unique_directory,
    )

    class FakeLLM:
        """按提示词类型返回固定 JSON，并走真实的 validator。"""

        def __init__(
            self,
            *,
            analysis=None,
            match=None,
            draft=None,
            extract=None,
            imported=None,
            semantic="supported",
            probe=True,
            fail_semantic=False,
        ):
            self.analysis = copy.deepcopy(analysis or SAMPLE_ANALYSIS)
            self.match = copy.deepcopy(match or SAMPLE_MATCH)
            self.draft = copy.deepcopy(draft or SAMPLE_DRAFT)
            self.extract = copy.deepcopy(extract or SAMPLE_EXTRACT)
            self.imported = copy.deepcopy(imported or SAMPLE_IMPORTED)
            self.semantic = semantic
            self.probe_ok = probe
            self.fail_semantic = fail_semantic
            self.calls = []

        def chat_json(self, system, user, *, validator=None, purpose="default", max_attempts=2):
            self.calls.append({"system": system, "user": user, "purpose": purpose})
            if "连接测试" in system:
                data = {"ok": True} if self.probe_ok else {"ok": False}
            elif "拆解一份职位描述" in system:
                data = copy.deepcopy(self.analysis)
            elif "逐条匹配" in system:
                data = copy.deepcopy(self.match)
            elif "选材并写出" in system:
                data = copy.deepcopy(self.draft)
            elif "简历事实核查员" in system:
                if self.fail_semantic:
                    raise LLMError("模拟语义核查失败")
                payload = user.rsplit("待核查条目：\n", 1)[-1]
                items = json.loads(payload)["items"]
                verdicts = []
                for item in items:
                    verdict = self.semantic(item["id"]) if callable(self.semantic) else self.semantic
                    verdicts.append({"id": item["id"], "verdict": verdict, "reason": "模拟核查理由"})
                data = {"verdicts": verdicts}
            elif "项目笔记" in system:
                data = copy.deepcopy(self.extract)
            elif "简历信息提取助手" in system:
                data = copy.deepcopy(self.imported)
            else:  # pragma: no cover
                raise AssertionError(f"未预期的提示词：{system[:60]}")
            if validator is not None:
                try:
                    return validator(data)
                except ValueError as exc:
                    raise LLMError(f"模型返回内容不符合要求：{exc}") from exc
            return data

        def probe(self):
            if not self.probe_ok:
                raise LLMError('模型返回内容不符合要求：应输出 JSON：{"ok": true}')


SAMPLE_ME_RAW = {
    "basics": {
        "name": "林舟",
        "subtitle": "北京 · 平台工程",
        "contacts": [
            "138-0000-0000",
            "lin@example.com",
            {"text": "GitHub", "url": "https://github.com/example"},
        ],
    },
    "education": [
        {"school": "示例大学", "location": "北京", "degree": "计算机科学硕士", "period": "2017–2019"}
    ],
    "experiences": [
        {
            "id": "alpha",
            "company": "甲公司",
            "unit": "算力平台",
            "role": "高级工程师",
            "location": "北京",
            "period": {"start": "2024-07", "end": "present"},
            "overview": ["负责算力池规划与调度，服务千卡级 GPU 池。"],
            "metrics": [{"label": "日任务吞吐", "value": "50 万 → 500 万"}],
        },
        {
            "id": "beta",
            "company": "乙公司",
            "role": "软件工程师",
            "location": "上海",
            "period": {"start": "2020-02", "end": "2024-06"},
            "overview": ["参与仿真调度系统建设。"],
        },
    ],
    "skills": [
        {"group": "语言", "items": ["Python", "Go"]},
        {"group": "平台", "items": ["Kubernetes", "Prometheus"]},
    ],
    "honors": ["最佳新人奖"],
}

SAMPLE_PROJECTS_RAW = [
    {
        "id": "alpha-scheduler",
        "name": "自研调度器",
        "kind": "work",
        "experience": "alpha",
        "ownership": "led",
        "summary": "面向仿真的自研任务调度器。",
        "actions": [
            "以自研调度器替代 K8s 默认调度，接管排队与优先级",
            {"text": "参与监控告警规则建设", "ownership": "participated"},
        ],
        "results": ["排队吞吐提升"],
        "metrics": [],
        "tech": ["Kubernetes", "GPU"],
        "themes": ["资源调度", "异构算力"],
    },
    {
        "id": "beta-inference",
        "name": "模型推理子系统",
        "kind": "work",
        "experience": "beta",
        "ownership": "core",
        "summary": "共享推理缓存子系统。",
        "actions": ["使用 Redis 推理缓存，按模型选择 CPU 或 GPU"],
        "results": [],
        "metrics": [],
        "tech": ["Redis", "C++"],
        "themes": ["模型推理", "缓存"],
    },
    {
        "id": "oss-proxy",
        "name": "llm-proxy",
        "kind": "personal",
        "ownership": "owned",
        "period": {"start": "2025-01", "end": "present"},
        "summary": "开源 LLM 代理。",
        "actions": ["实现 OpenAI 兼容代理与流式转发"],
        "results": ["GitHub 300 stars"],
        "metrics": [],
        "tech": ["Python", "FastAPI"],
        "themes": ["LLM 网关"],
        "links": [{"label": "GitHub", "url": "https://github.com/example/llm-proxy"}],
    },
]

SAMPLE_ANALYSIS = {
    "role_title": "平台工程高级工程师",
    "company": "示例科技",
    "summary": "需要大规模 GPU 调度与平台工程经验。",
    "requirements": [
        {"id": "R1", "text": "大规模 GPU 资源调度经验", "category": "domain", "priority": "must", "evidence": "负责大规模 GPU 资源调度"},
        {"id": "R2", "text": "Kubernetes 平台建设", "category": "hard_skill", "priority": "must", "evidence": "熟悉 Kubernetes"},
        {"id": "R3", "text": "可观测性体系", "category": "responsibility", "priority": "preferred", "evidence": "建设监控告警体系"},
        {"id": "R4", "text": "LLM 网关或推理经验", "category": "domain", "priority": "nice", "evidence": "有 LLM 网关经验优先"},
        {"id": "R5", "text": "Rust 开发经验", "category": "hard_skill", "priority": "preferred", "evidence": "熟悉 Rust 者优先"},
    ],
    "keywords": ["GPU", "Kubernetes", "调度", "可观测性", "LLM"],
}

SAMPLE_MATCH = {
    "matches": [
        {"requirement_id": "R1", "project_ids": ["alpha-scheduler"], "strength": "strong", "reason": "自研调度器接管排队与优先级"},
        {"requirement_id": "R2", "project_ids": ["alpha-scheduler"], "strength": "strong", "reason": "基于 Kubernetes 落地"},
        {"requirement_id": "R3", "project_ids": ["alpha-scheduler"], "strength": "partial", "reason": "卡片中有参与监控告警建设"},
        {"requirement_id": "R4", "project_ids": ["oss-proxy", "beta-inference"], "strength": "partial", "reason": "有 LLM 代理与推理缓存经验"},
        {"requirement_id": "R5", "project_ids": [], "strength": "gap", "reason": "项目库中没有 Rust 证据"},
    ],
    "project_ranking": [
        {"project_id": "alpha-scheduler", "score": 92, "reason": "调度与 K8s 直接相关"},
        {"project_id": "oss-proxy", "score": 55, "reason": "LLM 网关加分"},
        {"project_id": "beta-inference", "score": 45, "reason": "推理缓存部分相关"},
    ],
    "gaps": [{"requirement_id": "R5", "text": "Rust 开发经验", "advice": "项目库中无证据，不要写进简历。"}],
}

SAMPLE_DRAFT = {
    "headline": "算力平台与调度系统工程师",
    "summary": ["具备千卡级 GPU 池调度与自研调度器落地经验。", "熟悉 Kubernetes 与 Prometheus。"],
    "skills": [
        {"group": "平台", "items": ["Kubernetes", "Prometheus"]},
        {"group": "语言", "items": ["Python"]},
    ],
    "experience_intros": [{"experience_id": "alpha", "text": "负责算力池规划与调度，服务千卡级 GPU 池。"}],
    "bullets": [
        {
            "project_id": "alpha-scheduler",
            "text": "以自研调度器替代 K8s 默认调度，接管排队与优先级，排队吞吐提升。",
            "sources": ["a1", "r1"],
        },
        {
            "project_id": "oss-proxy",
            "text": "实现 OpenAI 兼容代理与流式转发，GitHub 获取 300 stars。",
            "sources": ["a1", "r1"],
        },
        {
            "project_id": "beta-inference",
            "text": "使用 Redis 推理缓存，按模型选择 CPU 或 GPU。",
            "sources": ["a1"],
        },
    ],
    "notes": "",
}

SAMPLE_EXTRACT = {
    "experience_id": "alpha",
    "new_experience": None,
    "project": {
        "id": "alpha-quota",
        "name": "配额系统",
        "kind": "work",
        "ownership": "owned",
        "summary": "多层级算力配额管理系统。",
        "actions": ["设计额度划分、转让和临时扩缩规则"],
        "results": [],
        "metrics": [],
        "tech": ["Spring Boot", "React"],
        "themes": ["配额治理", "全栈平台"],
    },
}

SAMPLE_IMPORTED = {
    "me": {
        "basics": {
            "name": "林舟",
            "subtitle": "北京 · 平台工程",
            "contacts": ["138-0000-0000", "lin@example.com", {"text": "GitHub", "url": "https://github.com/example"}],
        },
        "education": [
            {"school": "示例大学", "location": "北京", "degree": "计算机科学硕士", "period": "2017–2019"}
        ],
        "experiences": [
            {
                "id": "alpha",
                "company": "甲公司",
                "unit": "算力平台",
                "role": "高级工程师",
                "location": "北京",
                "period": {"start": "2024-07", "end": "present"},
                "overview": ["负责算力池规划与调度，服务千卡级 GPU 池。"],
                "metrics": [{"label": "日任务吞吐", "value": "50 万 → 500 万"}],
            },
            {
                "id": "beta",
                "company": "乙公司",
                "role": "软件工程师",
                "location": "上海",
                "period": {"start": "2020-02", "end": "2024-06"},
                "overview": ["参与仿真调度系统建设。"],
                "metrics": [],
            },
        ],
        "skills": [
            {"group": "语言", "items": ["Python", "Go"]},
            {"group": "平台", "items": ["Kubernetes", "Prometheus"]},
        ],
        "honors": ["最佳新人奖"],
    },
    "projects": [
        {
            "id": "alpha-scheduler",
            "name": "自研调度器",
            "kind": "work",
            "experience": "alpha",
            "ownership": "led",
            "summary": "面向仿真的自研任务调度器。",
            "actions": [
                "以自研调度器替代 K8s 默认调度，接管排队与优先级",
                {"text": "参与监控告警规则建设", "ownership": "participated"},
            ],
            "results": ["排队吞吐提升"],
            "metrics": [],
            "tech": ["Kubernetes", "GPU"],
            "themes": ["资源调度", "异构算力"],
        },
        {
            "id": "oss-proxy",
            "name": "llm-proxy",
            "kind": "personal",
            "ownership": "owned",
            "period": {"start": "2025-01", "end": "present"},
            "summary": "开源 LLM 代理。",
            "actions": ["实现 OpenAI 兼容代理与流式转发"],
            "results": ["GitHub 300 stars"],
            "metrics": [],
            "tech": ["Python", "FastAPI"],
            "themes": ["LLM 网关"],
            "links": [{"label": "GitHub", "url": "https://github.com/example/llm-proxy"}],
        },
    ],
}

SAMPLE_JD = (
    "岗位：平台工程高级工程师\n"
    "负责大规模 GPU 资源调度平台建设，要求熟悉 Kubernetes，具备监控告警体系经验；"
    "有 LLM 网关经验优先，熟悉 Rust 者优先。\n"
)

_ENV_KEYS = (
    "MDRESUME_CONFIG_DIR",
    "MDRESUME_LLM_BASE_URL",
    "MDRESUME_LLM_API_KEY",
    "MDRESUME_LLM_MODEL",
    "MDRESUME_LLM_FAST_MODEL",
    "MDRESUME_WORKSPACE",
    "XDG_CONFIG_HOME",
    "EDITOR",
    "VISUAL",
)


def snapshot_env():
    return {key: os.environ.get(key) for key in _ENV_KEYS}


def restore_env(snap):
    for key, value in snap.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


def clear_profile_env():
    for key in _ENV_KEYS:
        os.environ.pop(key, None)


def sample_me():
    me, errors, warnings = normalize_me(SAMPLE_ME_RAW)
    assert not errors and not warnings, (errors, warnings)
    return me


def sample_projects(me=None):
    me = me or sample_me()
    projects, errors, warnings = normalize_projects(SAMPLE_PROJECTS_RAW, me["experiences"])
    assert not errors and not warnings, (errors, warnings)
    return projects


def sample_draft(me=None, projects=None, pages=2):
    me = me or sample_me()
    projects = projects or sample_projects(me)
    return validate_draft(SAMPLE_DRAFT, me=me, projects=projects, pages=pages)


def run_cli(argv):
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        rc = main(argv)
    return rc, stdout.getvalue(), stderr.getvalue()


@unittest.skipUnless(HAS_YAML, "需要可选依赖 PyYAML：pip install -e '.[tailor]'")
class SchemaTests(unittest.TestCase):
    def test_normalize_me(self):
        me = sample_me()
        self.assertEqual(me["basics"]["name"], "林舟")
        self.assertEqual(len(me["experiences"]), 2)
        self.assertEqual(me["experiences"][0]["period"], {"start": "2024-07", "end": "present"})
        self.assertEqual(me["honors"], ["最佳新人奖"])

    def test_me_errors_and_warnings(self):
        raw = {
            "basics": {"name": "", "unknown": 1},
            "experiences": [
                {"id": "bad id", "company": "A", "role": "R", "period": {"start": "2024.07", "end": "2023-01"}},
                {"id": "dup", "company": "A", "role": "R", "period": {"start": "2024", "end": "present"}},
                {"id": "dup", "company": "B", "role": "R", "period": {"start": "2020", "end": "2021"}},
            ],
            "skills": [{"group": "语言", "items": []}],
        }
        _, errors, warnings = normalize_me(raw)
        joined = "\n".join(errors)
        self.assertIn("me.basics.name", joined)
        self.assertIn("id 只能包含", joined)
        self.assertIn("period.start", joined)
        self.assertIn("结束时间早于开始时间", joined)
        self.assertIn("id 重复：dup", joined)
        self.assertIn("skills[0].items", joined)
        self.assertTrue(any("me.basics.unknown" in w for w in warnings))

    def test_period_format(self):
        self.assertEqual(format_period({"start": "2024-07", "end": "present"}), "2024.07 – 至今")
        self.assertEqual(format_period({"start": "2020", "end": "2024-06"}), "2020 – 2024.06")
        self.assertEqual(format_period(None), "")

    def test_project_validation(self):
        me = sample_me()
        base = copy.deepcopy(SAMPLE_PROJECTS_RAW[0])
        bad = copy.deepcopy(base)
        bad.update({"id": "Bad_ID", "kind": "work", "experience": "ghost", "ownership": "boss", "actions": [], "metrics": [{"label": "x"}], "links": [{"label": "x", "url": "ftp://x"}]})
        project, errors, _ = normalize_project(bad, "p", experience_ids={"alpha"})
        self.assertIsNone(project)
        joined = "\n".join(errors)
        for expected in ("id 只能包含", "ownership 只能是", "experience 引用了不存在", "actions 至少需要一条", "metrics[0].value", "links[0].url"):
            self.assertIn(expected, joined)

        # 非工作项目 period 可省略（导入旧简历时无法确认时间），但会给出警告，简历中不显示时间
        personal = copy.deepcopy(SAMPLE_PROJECTS_RAW[2])
        personal.pop("period")
        project, errors, warnings = normalize_project(personal, "p", experience_ids={"alpha"})
        self.assertEqual(errors, [])
        self.assertEqual(project["id"], "oss-proxy")
        self.assertNotIn("period", project)
        self.assertTrue(any("没有 period" in w for w in warnings))
        bad_period = copy.deepcopy(SAMPLE_PROJECTS_RAW[2])
        bad_period["period"] = {"start": "2025-13", "end": "present"}
        project, errors, _ = normalize_project(bad_period, "p", experience_ids={"alpha"})
        self.assertIsNone(project)
        self.assertTrue(any("period.start" in e for e in errors))

        work_with_period_ok = copy.deepcopy(base)
        work_with_period_ok["period"] = {"start": "2024-07", "end": "present"}
        project, errors, _ = normalize_project(work_with_period_ok, "p", experience_ids={"alpha"})
        self.assertEqual(errors, [])
        self.assertEqual(project["experience"], "alpha")
        # 动作上的 ownership 覆盖被保留
        self.assertEqual(project["actions"][1], {"text": "参与监控告警规则建设", "ownership": "participated"})

    def test_project_warning_without_tags(self):
        raw = copy.deepcopy(SAMPLE_PROJECTS_RAW[0])
        raw["tech"] = []
        raw["themes"] = []
        _, errors, warnings = normalize_project(raw, "p", experience_ids={"alpha"})
        self.assertEqual(errors, [])
        self.assertTrue(any("没有 tech 也没有 themes" in w for w in warnings))

    def test_duplicate_project_ids(self):
        me = sample_me()
        raw = [copy.deepcopy(SAMPLE_PROJECTS_RAW[0]), copy.deepcopy(SAMPLE_PROJECTS_RAW[0])]
        projects, errors, _ = normalize_projects(raw, me["experiences"])
        self.assertEqual(len(projects), 1)
        self.assertTrue(any("id 重复" in e for e in errors))

    def test_jd_analysis_validation(self):
        data = {
            "role_title": " 后端工程师 ",
            "requirements": [
                {"text": "熟悉 Python", "priority": "必须", "category": "硬技能", "evidence": "Python"},
                {"id": "R1", "text": "熟悉 Go", "priority": "nice-to-have", "category": "hard"},
            ],
            "keywords": ["Python", 123, "", None],
        }
        out = validate_jd_analysis(data)
        self.assertEqual(out["role_title"], "后端工程师")
        self.assertEqual(out["requirements"][0]["priority"], "must")
        self.assertEqual(out["requirements"][0]["category"], "hard_skill")
        # 第二个需求 id 冲突时自动改用 R2
        self.assertEqual(out["requirements"][1]["id"], "R2")
        self.assertEqual(out["requirements"][1]["priority"], "nice")
        self.assertEqual(out["keywords"], ["Python", "123"])
        with self.assertRaises(ValueError):
            validate_jd_analysis({"requirements": []})

    def test_match_validation_fills_gaps_and_filters_unknown(self):
        me = sample_me()
        projects = sample_projects(me)
        analysis = validate_jd_analysis(SAMPLE_ANALYSIS)
        raw = {
            "matches": [
                {"requirement_id": "R1", "project_ids": ["alpha-scheduler", "ghost"], "strength": "strong", "reason": "ok"},
                {"requirement_id": "R2", "project_ids": ["ghost"], "strength": "strong", "reason": "bad"},
                {"requirement_id": "R3", "project_ids": ["alpha-scheduler"], "strength": "BOSS", "reason": "x"},
                {"requirement_id": "R99", "project_ids": ["alpha-scheduler"], "strength": "strong"},
            ],
            "project_ranking": [
                {"project_id": "alpha-scheduler", "score": 150},
                {"project_id": "ghost", "score": 99},
                {"project_id": "oss-proxy", "score": "bad"},
            ],
            "gaps": [{"requirement_id": "R2", "advice": "补真实项目"}],
        }
        out = validate_match(raw, analysis, projects)
        by_req = {m["requirement_id"]: m for m in out["matches"]}
        self.assertEqual(set(by_req), {"R1", "R2", "R3", "R4", "R5"})
        self.assertEqual(by_req["R1"]["project_ids"], ["alpha-scheduler"])
        self.assertEqual(by_req["R2"]["strength"], "gap")
        self.assertEqual(by_req["R3"]["strength"], "partial")
        self.assertEqual(by_req["R4"]["strength"], "gap")  # 模型漏掉的需求按缺口补
        self.assertEqual(out["project_ranking"][0], {"project_id": "alpha-scheduler", "score": 100, "reason": ""})
        self.assertEqual(out["project_ranking"][1]["score"], 0)
        gap_ids = {g["requirement_id"] for g in out["gaps"]}
        self.assertTrue({"R2", "R4", "R5"} <= gap_ids)
        advice = {g["requirement_id"]: g["advice"] for g in out["gaps"]}
        self.assertEqual(advice["R2"], "补真实项目")

    def test_draft_validation_filters_and_rejects(self):
        me = sample_me()
        projects = sample_projects(me)
        raw = copy.deepcopy(SAMPLE_DRAFT)
        raw["skills"] = [
            {"group": "平台", "items": ["Kubernetes", "Rust"]},   # Rust 不在清单里 -> 过滤
            {"group": "不存在", "items": ["X"]},
        ]
        raw["bullets"].append({"project_id": "ghost", "text": "x", "sources": ["a1"]})
        with self.assertRaises(ValueError):
            validate_draft(raw, me=me, projects=projects, pages=2)

        raw = copy.deepcopy(SAMPLE_DRAFT)
        raw["bullets"][0]["sources"] = ["a99"]
        with self.assertRaises(ValueError) as ctx:
            validate_draft(raw, me=me, projects=projects, pages=2)
        self.assertIn("a99", str(ctx.exception))

        raw = copy.deepcopy(SAMPLE_DRAFT)
        raw["skills"] = [{"group": "平台", "items": ["Kubernetes", "Rust"]}]
        raw["experience_intros"] = [{"experience_id": "alpha", "text": "  "}, {"experience_id": "ghost", "text": "x"}]
        out = validate_draft(raw, me=me, projects=projects, pages=2)
        self.assertEqual(out["skills"], [{"group": "平台", "items": ["Kubernetes"]}])
        self.assertEqual(out["experience_intros"], [])

        # 只返回无效技能时，回退到完整技能清单（不会丢失技能栏）
        raw = copy.deepcopy(SAMPLE_DRAFT)
        raw["skills"] = [{"group": "平台", "items": ["Rust"]}]
        out = validate_draft(raw, me=me, projects=projects, pages=2)
        self.assertEqual([g["group"] for g in out["skills"]], ["语言", "平台"])

    def test_draft_strips_accidental_list_prefixes(self):
        me = sample_me()
        projects = sample_projects(me)
        raw = copy.deepcopy(SAMPLE_DRAFT)
        raw["headline"] = "- 定位"
        raw["summary"] = ["1. 第一条优势", "• 第二条优势", "-5% 延迟不算前缀"]
        raw["bullets"][0]["text"] = "- 以自研调度器替代 K8s 默认调度，接管排队与优先级，排队吞吐提升。"
        out = validate_draft(raw, me=me, projects=projects, pages=2)
        self.assertEqual(out["headline"], "定位")
        self.assertEqual(out["summary"], ["第一条优势", "第二条优势", "-5% 延迟不算前缀"])
        self.assertTrue(out["bullets"][0]["text"].startswith("以自研调度器"))

    def test_draft_budget_truncation(self):
        me = sample_me()
        projects = sample_projects(me)
        raw = copy.deepcopy(SAMPLE_DRAFT)
        raw["summary"] = [f"优势{i}" for i in range(6)]
        raw["bullets"] = [
            {"project_id": "alpha-scheduler", "text": f"要点{i}", "sources": ["a1"]} for i in range(8)
        ]
        out = validate_draft(raw, me=me, projects=projects, pages=1)
        self.assertEqual(len(out["summary"]), 2)
        self.assertEqual(len(out["bullets"]), 5)
        out2 = validate_draft(raw, me=me, projects=projects, pages=2)
        self.assertEqual(len(out2["summary"]), 3)
        self.assertEqual(len(out2["bullets"]), 8)

    def test_draft_requires_content(self):
        me = sample_me()
        projects = sample_projects(me)
        raw = {"summary": ["只有总结"], "bullets": [], "experience_intros": []}
        with self.assertRaises(ValueError):
            validate_draft(raw, me=me, projects=projects, pages=2)

    def test_skill_catalog_falls_back_to_project_tech(self):
        me = sample_me()
        me["skills"] = []
        projects = sample_projects(me)
        catalog = candidate_skill_catalog(me, projects)
        self.assertEqual(catalog[0]["group"], "相关技术")
        self.assertIn("Kubernetes", catalog[0]["items"])
        raw = copy.deepcopy(SAMPLE_DRAFT)
        raw["skills"] = [{"group": "随便", "items": ["Python"]}]
        out = validate_draft(raw, me=me, projects=projects, pages=2)
        self.assertEqual(out["skills"][0]["group"], "相关技术")
        self.assertIn("Kubernetes", out["skills"][0]["items"])
        self.assertIn("Redis", out["skills"][0]["items"])

    def test_extracted_project_with_new_experience(self):
        me = sample_me()
        projects = sample_projects(me)
        raw = copy.deepcopy(SAMPLE_EXTRACT)
        raw["experience_id"] = ""
        raw["new_experience"] = {
            "id": "gamma",
            "company": "丙公司",
            "role": "工程师",
            "period": {"start": "2019-07", "end": "2020-01"},
        }
        raw["project"]["experience"] = "gamma"
        out = validate_extracted_project(raw, me=me, projects=projects)
        self.assertEqual(out["new_experience"]["id"], "gamma")
        self.assertEqual(out["project"]["experience"], "gamma")
        self.assertEqual(out["experience_id"], "gamma")

        bad = copy.deepcopy(SAMPLE_EXTRACT)
        bad["experience_id"] = "ghost"
        bad["project"]["experience"] = "ghost"
        with self.assertRaises(ValueError):
            validate_extracted_project(bad, me=me, projects=projects)

        dup = copy.deepcopy(SAMPLE_EXTRACT)
        dup["project"]["id"] = "oss-proxy"
        with self.assertRaises(ValueError):
            validate_extracted_project(dup, me=me, projects=projects)


@unittest.skipUnless(HAS_YAML, "需要可选依赖 PyYAML")
class AuditTests(unittest.TestCase):
    def test_good_draft_passes(self):
        me, projects, draft = sample_me(), sample_projects(), sample_draft()
        self.assertEqual(run_deterministic_audit(me, projects, draft), [])

    def test_quantities_extraction(self):
        self.assertEqual(extract_quantities("从 50 万提升到 500 万，利用率约 20% → 40%+"), {"50万", "500万", "20%", "40%+"})
        self.assertEqual(extract_quantities("P0 异常 30 分钟内发现，K8s 与 GPT-4"), {"30分钟"})
        self.assertEqual(extract_quantities("覆盖 10 万核 CPU 与千卡级 GPU 池"), {"10万核"})
        self.assertEqual(extract_quantities("2024.07 – 至今"), {"2024.07"})

    def test_tech_tokens_extraction(self):
        tokens = extract_tech_tokens("基于 K8s、Redis 和 C++ 实现，配合 CI/CD 与 Node.js")
        self.assertEqual(tokens, {"k8s", "redis", "c++", "ci", "cd", "node.js"})
        self.assertEqual(extract_tech_tokens("A 和 B，一个测试"), set())

    def test_fabricated_number_and_tech_are_flagged(self):
        me, projects, draft = sample_me(), sample_projects(), sample_draft()
        bad = copy.deepcopy(draft)
        bad["bullets"][0] = {
            "project_id": "beta-inference",
            "text": "使用 Redis 推理缓存并接入 Kafka，延迟降低 50%。",
            "sources": ["a1"],
        }
        issues = run_deterministic_audit(me, projects, bad)
        codes = {i["code"] for i in issues}
        self.assertIn("unsupported_number", codes)
        self.assertIn("unsupported_tech", codes)
        messages = "\n".join(i["message"] for i in issues)
        self.assertIn("50%", messages)
        self.assertIn("kafka", messages)

    def test_ownership_upgrade_is_flagged_and_source_override_allowed(self):
        me, projects, draft = sample_me(), sample_projects(), sample_draft()
        bad = copy.deepcopy(draft)
        bad["bullets"][2] = {
            "project_id": "beta-inference",
            "text": "负责 Redis 推理缓存，按模型选择 CPU 或 GPU。",
            "sources": ["a1"],
        }
        codes = [i["code"] for i in run_deterministic_audit(me, projects, bad)]
        self.assertIn("ownership_upgrade", codes)

        # 引用的是项目里明确写了“参与”的动作，原始文本自带“参与”，不能升级成“主导”
        bad2 = copy.deepcopy(draft)
        bad2["bullets"][0] = {
            "project_id": "alpha-scheduler",
            "text": "主导监控告警规则建设。",
            "sources": ["a2"],
        }
        codes2 = [i["code"] for i in run_deterministic_audit(me, projects, bad2)]
        self.assertIn("ownership_upgrade", codes2)

        # 原始事实本身写了“负责”时，即使项目默认 core 也允许保留原词
        me2, projects2, draft2 = sample_me(), sample_projects(), sample_draft()
        projects2[1]["actions"] = ["负责 Redis 推理缓存的选型与接入"]
        draft2["bullets"][2] = {"project_id": "beta-inference", "text": "负责 Redis 推理缓存的选型与接入。", "sources": ["a1"]}
        self.assertNotIn("ownership_upgrade", [i["code"] for i in run_deterministic_audit(me2, projects2, draft2)])

    def test_metric_must_be_cited(self):
        me, projects, draft = sample_me(), sample_projects(), sample_draft()
        projects[0]["metrics"] = [{"label": "GPU 计算利用率", "value": "20% → 40%+"}]
        projects[0]["actions"].append("优化单卡并发，将 GPU 计算利用率从 20% 提升到 40%+")
        bad = copy.deepcopy(draft)
        bad["bullets"][0] = {"project_id": "alpha-scheduler", "text": "优化单卡并发，GPU 计算利用率从 20% 提升到 40%+。", "sources": ["a1"]}
        codes = [i["code"] for i in run_deterministic_audit(me, projects, bad)]
        self.assertIn("unsupported_number", codes)
        ok = copy.deepcopy(bad)
        ok["bullets"][0]["sources"] = ["a3", "m1"]
        self.assertNotIn("unsupported_number", [i["code"] for i in run_deterministic_audit(me, projects, ok)])

    def test_summary_intro_and_headline_checks(self):
        me, projects, draft = sample_me(), sample_projects(), sample_draft()
        bad = copy.deepcopy(draft)
        bad["headline"] = "10 年 Rust 调度专家"
        bad["summary"] = ["服务 999 万日任务，搭建 Agent 平台。"]
        bad["experience_intros"] = [{"experience_id": "beta", "text": "负责仿真调度系统建设。"}]
        issues = run_deterministic_audit(me, projects, bad)
        by_item = {}
        for issue in issues:
            by_item.setdefault(issue.get("item"), set()).add(issue["code"])
        self.assertIn("unsupported_number", by_item.get("headline", set()))
        self.assertIn("unsupported_tech", by_item.get("headline", set()))
        self.assertIn("unsupported_number", by_item.get("summary-1", set()))
        self.assertIn("unsupported_tech", by_item.get("summary-1", set()))
        self.assertIn("ownership_upgrade", by_item.get("intro-beta", set()))
        # 原有 intro-alpha 的“负责”可由经历 overview 原文支持，不应误报
        self.assertNotIn("ownership_upgrade", by_item.get("intro-alpha", set()))

    def test_unsupported_skill_is_flagged(self):
        me, projects, draft = sample_me(), sample_projects(), sample_draft()
        bad = copy.deepcopy(draft)
        bad["skills"] = [{"group": "平台", "items": ["Kubernetes", "Rust"]}]
        codes = [i["code"] for i in run_deterministic_audit(me, projects, bad)]
        self.assertIn("unsupported_skill", codes)

    def test_claim_items_keep_all_skill_sources(self):
        me, projects, draft = sample_me(), sample_projects(), sample_draft()
        items = build_claim_items(me, projects, draft)
        summary = next(item for item in items if item["id"] == "summary-1")
        skill_refs = [s["ref"] for s in summary["sources"] if s["ref"].startswith("skill:")]
        self.assertEqual(len(skill_refs), 3)
        self.assertEqual(len(set(skill_refs)), 3)
        self.assertTrue(any(s["ref"] == "alpha-scheduler:a1" for s in summary["sources"]))
        self.assertTrue(any(s["ref"] == "experience:alpha:o1" for s in summary["sources"]))
        bullet1 = next(item for item in items if item["id"] == "bullet-1")
        refs = [s["ref"] for s in bullet1["sources"]]
        self.assertEqual(refs, ["alpha-scheduler:a1", "alpha-scheduler:r1", "alpha-scheduler:tags"])

    def test_semantic_verdict_merging(self):
        me, projects, draft = sample_me(), sample_projects(), sample_draft()
        items = build_claim_items(me, projects, draft)
        verdicts = [{"id": item["id"], "verdict": "supported", "reason": ""} for item in items]
        verdicts[0] = {"id": items[0]["id"], "verdict": "supported", "reason": ""}
        verdicts[1] = {"id": items[1]["id"], "verdict": "partial", "reason": "范围略大"}
        verdicts[2] = {"id": items[2]["id"], "verdict": "unsupported", "reason": "没有依据"}
        verdicts.pop()  # 最后一条缺失
        issues = merge_semantic_verdicts(items, verdicts)
        codes = [i["code"] for i in issues]
        self.assertIn("semantic_partial", codes)
        self.assertIn("semantic_unsupported", codes)
        self.assertIn("semantic_missing", codes)
        summary = summarize_issues(issues)
        self.assertEqual(summary["errors"], 1)
        self.assertEqual(summary["warnings"], 2)

    def test_audit_markdown_report(self):
        me, projects, draft = sample_me(), sample_projects(), sample_draft()
        items = build_claim_items(me, projects, draft)
        issues = run_deterministic_audit(me, projects, draft)
        audit = {
            "issues": issues,
            "items": items,
            "semantic": {"checked": True, "verdicts": [{"id": i["id"], "verdict": "supported", "reason": ""} for i in items]},
            "summary": summarize_issues(issues),
        }
        text = render_audit_markdown({**audit, "_projects": projects}, analysis=SAMPLE_ANALYSIS, match=validate_match(SAMPLE_MATCH, validate_jd_analysis(SAMPLE_ANALYSIS), projects))
        self.assertIn("# 简历审计报告", text)
        self.assertIn("结论：**通过**", text)
        self.assertIn("有依据", text)
        self.assertIn("alpha-scheduler:a1", text)
        self.assertIn("R5", text)
        self.assertIn("缺口", text)


@unittest.skipUnless(HAS_YAML, "需要可选依赖 PyYAML")
class TailorRenderTests(unittest.TestCase):
    def test_resume_markdown_structure(self):
        me, projects, draft = sample_me(), sample_projects(), sample_draft()
        md = render_resume_markdown(me, projects, draft)
        lines = md.splitlines()
        self.assertEqual(lines[0], "# 林舟")
        self.assertIn("北京 · 平台工程", md)
        self.assertIn("[GitHub](https://github.com/example)", md)
        self.assertIn("## 个人优势", md)
        self.assertIn("**算力平台与调度系统工程师**", md)
        self.assertIn("### 甲公司 · 算力平台｜北京｜高级工程师｜2024.07 – 至今", md)
        self.assertIn("### 乙公司｜上海｜软件工程师｜2020.02 – 2024.06", md)
        self.assertIn("### llm-proxy · [GitHub](https://github.com/example/llm-proxy)｜个人项目｜2025.01 – 至今", md)
        # 技能多条应属于同一个列表（中间不能有空行）
        skill_block = md.split("## 个人技能", 1)[1].split("## 教育背景", 1)[0].strip().splitlines()
        self.assertEqual(skill_block, ["- **平台**：Kubernetes；Prometheus", "- **语言**：Python"])
        self.assertIn("### 示例大学 · 北京｜计算机科学硕士｜2017–2019", md)
        self.assertIn("## 荣誉奖项", md)
        self.assertTrue(md.endswith("\n"))
        # 章节顺序
        self.assertLess(md.index("## 工作经历"), md.index("## 项目经历"))
        self.assertLess(md.index("## 项目经历"), md.index("## 个人技能"))
        self.assertLess(md.index("## 个人技能"), md.index("## 教育背景"))
        # 能直接交给 mdresume 渲染，日期条目被右对齐
        html = render_html(md)
        # 2 段工作经历 + 1 个个人项目 + 1 段教育背景：日期都应被右对齐
        self.assertEqual(html.count('<h3 class="entry">'), 4)
        self.assertIn('<span class="entry-date">2025.01 – 至今</span>', html)

    def test_work_experience_without_selected_bullets_keeps_overview(self):
        me, projects, draft = sample_me(), sample_projects(), sample_draft()
        draft["bullets"] = [b for b in draft["bullets"] if b["project_id"] != "beta-inference"]
        draft["experience_intros"] = []
        md = render_resume_markdown(me, projects, draft)
        self.assertIn("### 乙公司｜上海｜软件工程师｜2020.02 – 2024.06", md)
        self.assertIn("参与仿真调度系统建设。", md)

    def test_match_report(self):
        me = sample_me()
        projects = sample_projects(me)
        analysis = validate_jd_analysis(SAMPLE_ANALYSIS)
        match = validate_match(SAMPLE_MATCH, analysis, projects)
        report = render_match_markdown(analysis, match, projects)
        self.assertIn("# JD 匹配报告：平台工程高级工程师 @ 示例科技", report)
        self.assertIn("| R1 | 必须 | 大规模 GPU 资源调度经验 | 自研调度器 | 强匹配 |", report)
        self.assertIn("| R5 | 优先 | Rust 开发经验 | — | 缺口 |", report)
        self.assertIn("## 缺口", report)
        self.assertIn("不要写进简历", report)
        self.assertIn("**R1**：负责大规模 GPU 资源调度", report)
        self.assertIn("**自研调度器**（`alpha-scheduler`）— 92 分", report)


@unittest.skipUnless(HAS_YAML, "需要可选依赖 PyYAML")
class ConfigAndClientTests(unittest.TestCase):
    def setUp(self):
        self._env = snapshot_env()
        clear_profile_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        os.environ["MDRESUME_CONFIG_DIR"] = str(self.dir / "config")
        self.server = None

    def tearDown(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
        restore_env(self._env)
        self.tmp.cleanup()

    def test_config_save_load_env_override(self):
        self.assertIsNone(load_llm_config(required=False))
        with self.assertRaises(MdResumeError):
            load_llm_config(required=True)
        path = save_llm_config("https://api.example.com/v1/", "sk-secret-key-123", "model-a", "model-b")
        self.assertEqual(path, self.dir / "config" / "config.json")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        cfg = load_llm_config()
        self.assertEqual(cfg.base_url, "https://api.example.com/v1")
        self.assertEqual(cfg.model_for("default"), "model-a")
        self.assertEqual(cfg.model_for("fast"), "model-b")
        self.assertEqual(cfg.endpoint(), "https://api.example.com/v1/chat/completions")
        self.assertEqual(mask_key("sk-secret-key-123"), "sk-…-123")
        self.assertEqual(mask_key("short"), "*****")
        os.environ[ENV_BASE_URL] = "https://override.example/v1"
        os.environ[ENV_MODEL] = "override-model"
        os.environ[ENV_API_KEY] = "override-key"
        cfg2 = load_llm_config()
        self.assertEqual((cfg2.base_url, cfg2.model, cfg2.api_key), ("https://override.example/v1", "override-model", "override-key"))
        self.assertTrue(delete_llm_config())
        self.assertFalse(delete_llm_config())

    def test_endpoint_url(self):
        self.assertEqual(chat_completions_url("https://x/v1"), "https://x/v1/chat/completions")
        self.assertEqual(chat_completions_url("https://x/v1/chat/completions"), "https://x/v1/chat/completions")

    def test_parse_json_response(self):
        self.assertEqual(parse_json_response('{"a": 1}'), {"a": 1})
        self.assertEqual(parse_json_response('```json\n{"a": 2}\n```'), {"a": 2})
        self.assertEqual(parse_json_response('说明文字：{"a": 3} 后面还有字'), {"a": 3})
        self.assertEqual(parse_json_response('[1, 2]'), [1, 2])
        with self.assertRaises(ValueError):
            parse_json_response("没有 JSON")
        with self.assertRaises(ValueError):
            parse_json_response("")

    def _start_server(self, responses):
        requests_log = []
        responses = list(responses)

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                requests_log.append({"path": self.path, "headers": dict(self.headers), "body": body})
                if len(responses) > 1:
                    status, payload = responses.pop(0)
                else:
                    status, payload = responses[0]
                if isinstance(payload, dict) and payload.get("__incomplete_chunked__"):
                    # 模拟服务端/代理在 chunked 响应中途断开：声明 chunked 但不发送任何块
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Transfer-Encoding", "chunked")
                    self.end_headers()
                    self.wfile.flush()
                    self.close_connection = True
                    return
                if isinstance(payload, dict) and "__raw_body__" in payload:
                    data = str(payload["__raw_body__"]).encode("utf-8")
                else:
                    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        port = self.server.server_address[1]
        return f"http://127.0.0.1:{port}/v1", requests_log

    @staticmethod
    def _chat_ok(content):
        return {"choices": [{"message": {"role": "assistant", "content": content}}]}

    def test_llm_client_request_and_retry(self):
        base, log = self._start_server(
            [
                (200, self._chat_ok('{"ok": false}')),
                (200, self._chat_ok('{"ok": true, "value": 3}')),
            ]
        )
        client = LLMClient(LLMConfig(base_url=base, api_key="secret", model="m1"), retry_delay=0)
        result = client.chat_json(
            "系统提示",
            "用户问题",
            validator=lambda d: d if isinstance(d, dict) and d.get("ok") is True else (_ for _ in ()).throw(ValueError("需要 ok")),
        )
        self.assertEqual(result, {"ok": True, "value": 3})
        self.assertEqual(len(log), 2)
        self.assertEqual(log[0]["path"], "/v1/chat/completions")
        self.assertEqual(log[0]["headers"].get("Authorization"), "Bearer secret")
        self.assertEqual(log[0]["headers"].get("Accept-Encoding"), "identity")
        self.assertEqual(log[0]["headers"].get("Connection"), "close")
        self.assertEqual(log[0]["body"]["model"], "m1")
        self.assertEqual([m["role"] for m in log[0]["body"]["messages"]], ["system", "user"])
        self.assertEqual(log[0]["body"]["messages"][1]["content"], "用户问题")
        # 第二次重试请求包含原始问题、错误回复与纠正提示
        second_messages = log[1]["body"]["messages"]
        self.assertEqual([m["role"] for m in second_messages], ["system", "user", "assistant", "user", "user"])
        self.assertIn('{"ok": false}', second_messages[2]["content"])
        self.assertIn("需要 ok", second_messages[3]["content"])

    def test_llm_client_retries_incomplete_chunked_response(self):
        # 复现：服务端返回 Transfer-Encoding: chunked 后中途断开，Python 3.9 的
        # http.client 会抛 IncompleteRead；客户端应自动重试而不是把堆栈抛给用户。
        base, log = self._start_server(
            [
                (200, {"__incomplete_chunked__": True}),
                (200, self._chat_ok('{"ok": true}')),
            ]
        )
        client = LLMClient(LLMConfig(base_url=base, api_key="", model="m1"), retry_delay=0)
        client.probe()
        self.assertEqual(len(log), 2)

    def test_llm_client_incomplete_chunked_exhausts_retries_cleanly(self):
        base, log = self._start_server([(200, {"__incomplete_chunked__": True})])
        client = LLMClient(LLMConfig(base_url=base, api_key="", model="m1"), retry_delay=0)
        with self.assertRaises(LLMError) as ctx:
            client.probe()
        self.assertIn("响应中断", str(ctx.exception))
        self.assertIn("分块响应未完整结束", str(ctx.exception))
        self.assertEqual(len(log), 3)

    def test_llm_client_retries_invalid_json_body(self):
        base, log = self._start_server(
            [
                (200, {"__raw_body__": "这不是 JSON"}),
                (200, self._chat_ok('{"ok": true}')),
            ]
        )
        client = LLMClient(LLMConfig(base_url=base, api_key="", model="m1"), retry_delay=0)
        client.probe()
        self.assertEqual(len(log), 2)

    def test_llm_client_retries_http_500_then_succeeds(self):
        base, log = self._start_server(
            [
                (500, {"error": {"message": "temporary"}}),
                (200, self._chat_ok('{"ok": true}')),
            ]
        )
        client = LLMClient(LLMConfig(base_url=base, api_key="", model="m1"), retry_delay=0)
        client.probe()
        self.assertEqual(len(log), 2)
        self.assertNotIn("Authorization", log[0]["headers"])

    def test_llm_client_http_401_raises(self):
        base, log = self._start_server([(401, {"error": {"message": "bad key"}})])
        client = LLMClient(LLMConfig(base_url=base, api_key="wrong", model="m1"), retry_delay=0)
        with self.assertRaises(LLMError) as ctx:
            client.probe()
        self.assertIn("HTTP 401", str(ctx.exception))
        self.assertIn("bad key", str(ctx.exception))
        self.assertEqual(len(log), 1)

    def test_llm_client_connection_error(self):
        client = LLMClient(LLMConfig(base_url="http://127.0.0.1:1/v1", api_key="", model="m1"), retry_delay=0)
        with self.assertRaises(LLMError) as ctx:
            client.probe()
        self.assertIn("无法连接模型接口", str(ctx.exception))

    def test_connect_cli_flow(self):
        fake = FakeLLM()
        with patch("mdresume.tailor.cli.LLMClient", lambda *args, **kwargs: fake):
            rc, out, err = run_cli(
                ["connect", "--base-url", "http://fake.local/v1", "--api-key", "sk-test-12345", "--model", "model-x", "--fast-model", "model-fast"]
            )
            self.assertEqual(rc, 0, err)
            self.assertIn("连接测试通过", out)
            self.assertIn("已保存配置", out)
            cfg = load_llm_config()
            self.assertEqual((cfg.base_url, cfg.model, cfg.fast_model), ("http://fake.local/v1", "model-x", "model-fast"))
            rc, out, err = run_cli(["connect", "--check"])
            self.assertEqual(rc, 0, err)
            self.assertIn("连接测试通过", out)
            self.assertNotIn("sk-test-12345", out)
            # 非交互且未给参数：报错
            rc, out, err = run_cli(["connect"])
            self.assertEqual(rc, 1)
            self.assertIn("--base-url", err)
            rc, out, err = run_cli(["connect", "--reset"])
            self.assertEqual(rc, 0, out)
            self.assertFalse((self.dir / "config" / "config.json").exists())

    def test_connect_cli_failed_probe_returns_1(self):
        fake = FakeLLM(probe=False)
        with patch("mdresume.tailor.cli.LLMClient", lambda *args, **kwargs: fake):
            rc, out, err = run_cli(["connect", "--base-url", "http://fake.local/v1", "--model", "m", "--no-test"])
            self.assertEqual(rc, 0, err)
            self.assertIn("跳过连接测试", out)
            rc, out, err = run_cli(["connect", "--check"])
            self.assertEqual(rc, 1)
            self.assertIn("不符合要求", err)


@unittest.skipUnless(HAS_YAML, "需要可选依赖 PyYAML")
class StorageAndPipelineTests(unittest.TestCase):
    def setUp(self):
        self._env = snapshot_env()
        clear_profile_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self._cwd = os.getcwd()
        os.environ["MDRESUME_CONFIG_DIR"] = str(self.dir / "config")
        self.ws_dir = self.dir / "ws"
        self.ws_dir.mkdir()

    def tearDown(self):
        os.chdir(self._cwd)
        restore_env(self._env)
        self.tmp.cleanup()

    def _make_workspace(self):
        os.chdir(self.ws_dir)
        ws = Workspace(self.ws_dir)
        save_me(ws, sample_me())
        save_projects(ws, sample_projects())
        return ws

    def test_workspace_discovery_and_roundtrip(self):
        ws = self._make_workspace()
        nested = self.ws_dir / "a" / "b"
        nested.mkdir(parents=True)
        self.assertEqual(discover_workspace(nested).root, self.ws_dir.resolve())
        self.assertTrue(discover_workspace(nested).legacy)
        other = self.dir / "other"
        other.mkdir()
        with self.assertRaises(MdResumeError) as ctx:
            discover_workspace(other)
        self.assertIn("startworkspace", str(ctx.exception))
        self.assertFalse(discover_workspace(other, required=False).located)
        self.assertEqual(discover_workspace(other, required=False).root, other.resolve())
        os.environ["MDRESUME_WORKSPACE"] = str(self.ws_dir)
        self.assertEqual(discover_workspace(other).root, self.ws_dir.resolve())
        me, errors, _ = load_me(ws)
        projects, perrors, _ = load_projects(ws, me)
        self.assertEqual((errors, perrors), ([], []))
        self.assertEqual(len(projects), 3)

    def test_missing_files_report_errors(self):
        ws = Workspace(self.dir / "empty")
        me, errors, _ = load_me(ws)
        self.assertTrue(any("me.yaml" in e for e in errors))
        projects, perrors, _ = load_projects(ws, me)
        self.assertTrue(any("projects.yaml" in e for e in perrors))
        self.assertEqual(projects, [])
        me2, errors2, _ = load_me(ws, allow_missing=True)
        self.assertEqual((me2["experiences"], errors2), ([], []))

    def test_append_experience_creates_me_when_missing(self):
        ws = Workspace(self.dir / "new-ws")
        exp = {"id": "e1", "company": "A", "role": "R", "period": {"start": "2024-01", "end": "present"}, "overview": [], "metrics": []}
        append_experience(ws, exp)
        self.assertTrue(ws.me_path.is_file())
        me, errors, _ = load_me(ws)
        self.assertEqual([e["id"] for e in me["experiences"]], ["e1"])
        self.assertTrue(any("basics.name" in e for e in errors))

    def test_unique_directory_and_application_stem(self):
        base = self.dir / "apps"
        base.mkdir()
        d1 = unique_directory(base, "示例科技-平台工程师-20261216")
        d1.mkdir()
        d2 = unique_directory(base, "示例科技-平台工程师-20261216")
        self.assertNotEqual(d1, d2)
        self.assertTrue(d2.name.endswith("-2"))
        stem = application_stem({"company": "示例科技", "role_title": "平台工程师"})
        self.assertTrue(stem.startswith("示例科技-平台工程师-"))
        self.assertEqual(application_stem({}), "jd-" + __import__("datetime").datetime.now().strftime("%Y%m%d"))

    def test_pdf_page_count_fallback(self):
        from mdresume.tailor import pipeline as pipeline_mod

        pdf = self.dir / "fake.pdf"
        pdf.write_bytes(b"%PDF-1.4 " + b"/Type /Page /Type /Page /Type /Pages ")
        with patch.object(pipeline_mod.shutil, "which", return_value=None):
            self.assertEqual(pdf_page_count(pdf), 2)

    def test_run_tailor_review_cancel_creates_no_files(self):
        ws = self._make_workspace()
        me, projects = sample_me(), sample_projects()
        fake = FakeLLM()
        result = run_tailor(
            llm=fake,
            workspace=ws,
            me=me,
            projects=projects,
            jd_text=SAMPLE_JD,
            pages=2,
            review_callback=lambda analysis, match: False,
        )
        self.assertTrue(result["cancelled"])
        self.assertFalse(ws.applications_dir.exists())
        self.assertEqual(len(fake.calls), 2)  # 只调用了 JD 分析和匹配，没调用草稿

    def test_run_tailor_full_without_pdf_and_semantic(self):
        ws = self._make_workspace()
        me, projects = sample_me(), sample_projects()
        fake = FakeLLM()
        out = self.dir / "app"
        result = run_tailor(
            llm=fake,
            workspace=ws,
            me=me,
            projects=projects,
            jd_text=SAMPLE_JD,
            pages=2,
            out_dir=out,
            render_pdf=False,
        )
        self.assertFalse(result["cancelled"])
        self.assertIsNone(result["pdf_path"])
        self.assertEqual(result["audit"]["summary"], {"errors": 0, "warnings": 0, "total": 0})
        self.assertTrue(result["audit"]["semantic"]["checked"])
        for name in ("jd.txt", "profile.snapshot.json", "jd_analysis.json", "match.json", "match.md", "draft.json", "resume.md", "state.json", "audit.json", "audit.md"):
            self.assertTrue((out / name).is_file(), name)
        self.assertFalse((out / "resume.pdf").exists())
        state = json.loads((out / "state.json").read_text(encoding="utf-8"))
        self.assertFalse(state["pdf"])
        self.assertEqual(state["target_pages"], 2)
        # audit 可以脱离原 workspace 重新运行
        os.chdir(self.dir)
        audited = run_audit_from_dir(out, llm=None, semantic=False)
        self.assertEqual(audited["audit"]["summary"]["errors"], 0)
        self.assertIn("--no-llm", audited["audit"]["semantic"]["skipped_reason"])

    def test_semantic_failure_is_warning_not_crash(self):
        ws = self._make_workspace()
        fake = FakeLLM(fail_semantic=True)
        out = self.dir / "app-semantic-fail"
        result = run_tailor(
            llm=fake,
            workspace=ws,
            me=sample_me(),
            projects=sample_projects(),
            jd_text=SAMPLE_JD,
            pages=2,
            out_dir=out,
            render_pdf=False,
        )
        self.assertFalse(result["audit"]["semantic"]["checked"])
        self.assertIn("模拟语义核查失败", result["audit"]["semantic"]["skipped_reason"])
        codes = [i["code"] for i in result["audit"]["issues"]]
        self.assertIn("semantic_failed", codes)
        self.assertEqual(result["audit"]["summary"]["errors"], 0)

    def test_semantic_unsupported_marks_error(self):
        ws = self._make_workspace()
        fake = FakeLLM(semantic=lambda item_id: "unsupported" if item_id == "bullet-1" else "supported")
        out = self.dir / "app-semantic-bad"
        result = run_tailor(
            llm=fake,
            workspace=ws,
            me=sample_me(),
            projects=sample_projects(),
            jd_text=SAMPLE_JD,
            pages=2,
            out_dir=out,
            render_pdf=False,
        )
        issues = result["audit"]["issues"]
        self.assertTrue(any(i["code"] == "semantic_unsupported" and i.get("item") == "bullet-1" for i in issues))
        self.assertEqual(result["audit"]["summary"]["errors"], 1)

    def test_page_overflow_is_a_warning_when_auditing_directory(self):
        from mdresume.tailor import pipeline as pipeline_mod

        ws = self._make_workspace()
        out = self.dir / "app-pages"
        run_tailor(
            llm=FakeLLM(),
            workspace=ws,
            me=sample_me(),
            projects=sample_projects(),
            jd_text=SAMPLE_JD,
            pages=2,
            out_dir=out,
            render_pdf=False,
        )
        (out / "resume.pdf").write_bytes(b"%PDF-1.4 /Type /Page /Type /Page /Type /Pages ")
        state = json.loads((out / "state.json").read_text(encoding="utf-8"))
        state["target_pages"] = 1
        (out / "state.json").write_text(json.dumps(state), encoding="utf-8")
        with patch.object(pipeline_mod.shutil, "which", return_value=None):
            audited = run_audit_from_dir(out, llm=None, semantic=False)
        issues = audited["audit"]["issues"]
        overflow = [i for i in issues if i["code"] == "page_overflow"]
        self.assertEqual(len(overflow), 1)
        self.assertEqual(overflow[0]["severity"], "warning")
        self.assertIn("实际 2 页", overflow[0]["message"])
        self.assertEqual(audited["audit"]["summary"]["errors"], 0)
        self.assertEqual(audited["audit"]["summary"]["warnings"], 1)

    def test_audit_detects_bad_draft_from_directory(self):
        ws = self._make_workspace()
        out = self.dir / "app-bad"
        fake = FakeLLM()
        result = run_tailor(
            llm=fake,
            workspace=ws,
            me=sample_me(),
            projects=sample_projects(),
            jd_text=SAMPLE_JD,
            pages=2,
            out_dir=out,
            render_pdf=False,
        )
        draft = json.loads((out / "draft.json").read_text(encoding="utf-8"))
        draft["bullets"][2] = {"project_id": "beta-inference", "text": "主导 Redis 缓存，延迟降低 80%。", "sources": ["a1"]}
        (out / "draft.json").write_text(json.dumps(draft, ensure_ascii=False), encoding="utf-8")
        audited = run_audit_from_dir(out, llm=None, semantic=False)
        codes = {i["code"] for i in audited["audit"]["issues"]}
        self.assertIn("unsupported_number", codes)
        self.assertIn("ownership_upgrade", codes)
        self.assertGreaterEqual(audited["audit"]["summary"]["errors"], 2)


@unittest.skipUnless(HAS_YAML, "需要可选依赖 PyYAML")
class TailorCliTests(unittest.TestCase):
    def setUp(self):
        self._env = snapshot_env()
        clear_profile_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self._cwd = os.getcwd()
        self.ws_dir = self.dir / "ws"
        self.ws_dir.mkdir()
        os.environ["MDRESUME_CONFIG_DIR"] = str(self.dir / "config")
        os.environ[ENV_BASE_URL] = "http://fake.local/v1"
        os.environ[ENV_MODEL] = "fake-model"
        os.environ[ENV_API_KEY] = "fake-key"
        self.ws = Workspace(self.ws_dir)
        os.chdir(self.ws_dir)
        self.fake = FakeLLM()

    def tearDown(self):
        os.chdir(self._cwd)
        restore_env(self._env)
        self.tmp.cleanup()

    def _write_profile(self):
        save_me(self.ws, sample_me())
        save_projects(self.ws, sample_projects())
        (self.ws_dir / "jd.txt").write_text(SAMPLE_JD, encoding="utf-8")

    def _run_with_fake(self, argv):
        with patch("mdresume.tailor.cli.LLMClient", lambda config: self.fake):
            return run_cli(argv)

    def test_check_and_list(self):
        rc, out, err = run_cli(["check"])
        self.assertEqual(rc, 1)
        self.assertIn("startworkspace", err)
        self._write_profile()
        rc, out, err = run_cli(["check"])
        self.assertEqual(rc, 0, out)
        self.assertIn("校验通过", out)
        rc, out, err = run_cli(["list", "--json"])
        data = json.loads(out)
        self.assertEqual([p["id"] for p in data], ["alpha-scheduler", "beta-inference", "oss-proxy"])
        rc, out, err = run_cli(["list"])
        self.assertEqual(rc, 0)
        self.assertIn("alpha-scheduler", out)
        self.assertIn("共 3 个项目", out)

    def test_add_file_remove_and_edit(self):
        self._write_profile()
        card = copy.deepcopy(SAMPLE_PROJECTS_RAW[0])
        card["id"] = "alpha-extra"
        card["name"] = "新增项目"
        card_path = self.ws_dir / "card.yaml"
        card_path.write_text(yaml.safe_dump(card, allow_unicode=True, sort_keys=False), encoding="utf-8")

        rc, out, err = run_cli(["add", "--file", str(card_path)])
        self.assertEqual(rc, 1)  # 非交互环境没有 --yes
        self.assertIn("--yes", err)
        rc, out, err = run_cli(["add", "--file", str(card_path), "--yes"])
        self.assertEqual(rc, 0, err)
        self.assertIn("已保存 1 个项目", out)
        rc, out, err = run_cli(["list", "--json"])
        self.assertEqual(len(json.loads(out)), 4)

        # 重复 ID
        rc, out, err = run_cli(["add", "--file", str(card_path), "--yes"])
        self.assertEqual(rc, 1)
        self.assertIn("已存在", err)

        # 删除
        rc, out, err = run_cli(["remove", "alpha-extra"])
        self.assertEqual(rc, 1)
        self.assertIn("--yes", err)
        rc, out, err = run_cli(["remove", "alpha-extra", "--yes"])
        self.assertEqual(rc, 0, err)
        self.assertIn("已删除项目", out)
        rc, out, err = run_cli(["remove", "ghost", "--yes"])
        self.assertEqual(rc, 1)

        # 编辑器：用 true 模拟不改文件
        os.environ["EDITOR"] = "true"
        rc, out, err = run_cli(["edit"])
        self.assertEqual(rc, 0, out)
        rc, out, err = run_cli(["edit", "alpha-scheduler"])
        self.assertEqual(rc, 0, out)
        rc, out, err = run_cli(["edit", "ghost"])
        self.assertEqual(rc, 1)
        rc, out, err = run_cli(["edit", "me"])
        self.assertEqual(rc, 0, out)

    def test_edit_me_creates_template_that_fails_check(self):
        os.environ["EDITOR"] = "true"
        ws = Workspace(self.ws_dir)
        self.assertFalse(ws.me_path.exists())
        rc, out, err = run_cli(["startworkspace", "demo", "."])
        self.assertEqual(rc, 0, err)
        self.assertTrue(ws.me_path.exists())
        rc, out, err = run_cli(["edit", "me"])
        self.assertEqual(rc, 1)
        self.assertIn("me.basics.name", out)

    def test_add_interactive_with_existing_experience(self):
        self._write_profile()

        class FakeStdin:
            def isatty(self):
                return True

        answers = [
            "",  # 项目类型：默认 work
            "1",  # 所属经历：alpha
            "alpha-quota",  # 项目 ID
            "配额系统",  # 名称
            "2",  # 贡献级别：owned
            "多层级算力配额管理系统。",  # 简介
            "",  # 背景
            "设计额度划分与转让规则",  # 动作 1
            "",  # 动作结束
            "",  # 结果为空
            "覆盖部门数 | 12 个 | 全公司",  # 指标
            "",  # 指标结束
            "Spring Boot, React",  # 技术
            "配额治理、全栈平台",  # 主题
            "",  # 确认保存（默认 Y）
        ]
        with patch("builtins.input", side_effect=answers) as mocked_input, patch("sys.stdin", FakeStdin()):
            rc, out, err = run_cli(["add"])
        self.assertEqual(rc, 0, err)
        self.assertEqual(mocked_input.call_count, len(answers))
        self.assertIn("已保存 1 个项目", out)
        data = json.loads(run_cli(["list", "--json"])[1])
        added = next(p for p in data if p["id"] == "alpha-quota")
        self.assertEqual(added["ownership"], "owned")
        self.assertEqual(added["experience"], "alpha")
        self.assertEqual(added["metrics"], [{"label": "覆盖部门数", "value": "12 个", "scope": "全公司"}])
        self.assertEqual(added["tech"], ["Spring Boot", "React"])
        self.assertEqual(added["themes"], ["配额治理", "全栈平台"])

    def test_add_interactive_with_new_experience(self):
        self._write_profile()

        class FakeStdin:
            def isatty(self):
                return True

        answers = [
            "",  # 项目类型：默认 work
            "",  # 所属经历：默认（最后一项）新建经历
            "gamma",  # 新经历 id
            "丙公司",  # 公司
            "",  # 部门
            "工程师",  # 职位
            "",  # 地点
            "2019-07",  # 开始时间
            "2020-01",  # 结束时间
            "gamma-tool",  # 项目 ID
            "内部工具",  # 名称
            "",  # 贡献级别：默认 core
            "内部研发效率工具。",  # 简介
            "",  # 背景
            "实现自动化发布脚本",  # 动作 1
            "",  # 动作结束
            "",  # 结果为空
            "",  # 指标为空
            "Python",  # 技术
            "效率工具",  # 主题
            "",  # 确认保存（默认 Y）
        ]
        with patch("builtins.input", side_effect=answers) as mocked_input, patch("sys.stdin", FakeStdin()):
            rc, out, err = run_cli(["add"])
        self.assertEqual(rc, 0, err)
        self.assertEqual(mocked_input.call_count, len(answers))
        self.assertIn("同时新增工作经历", out)
        me, errors, _ = load_me(Workspace(self.ws_dir))
        self.assertEqual(errors, [])
        gamma = next(e for e in me["experiences"] if e["id"] == "gamma")
        self.assertEqual(gamma["company"], "丙公司")
        self.assertEqual(gamma["period"], {"start": "2019-07", "end": "2020-01"})
        projects, perrors, _ = load_projects(Workspace(self.ws_dir), me)
        self.assertEqual(perrors, [])
        added = next(p for p in projects if p["id"] == "gamma-tool")
        self.assertEqual(added["experience"], "gamma")
        self.assertEqual(run_cli(["check"])[0], 0)

    def test_add_notes_with_fake_llm(self):
        self._write_profile()
        notes = self.ws_dir / "notes.md"
        notes.write_text("做了一个配额系统，负责设计额度规则。", encoding="utf-8")
        rc, out, err = self._run_with_fake(["add", str(notes), "--yes"])
        self.assertEqual(rc, 0, err)
        self.assertIn("alpha-quota", out)
        rc, out, err = run_cli(["list", "--json"])
        ids = [p["id"] for p in json.loads(out)]
        self.assertIn("alpha-quota", ids)
        self.assertEqual(len(self.fake.calls), 1)
        self.assertIn("配额系统", self.fake.calls[0]["user"])

    def test_add_notes_with_new_experience(self):
        self._write_profile()
        extract = {
            "experience_id": "",
            "new_experience": {
                "id": "gamma",
                "company": "丙公司",
                "role": "工程师",
                "period": {"start": "2019-07", "end": "2020-01"},
            },
            "project": {
                "id": "gamma-gateway",
                "name": "网关重构",
                "kind": "work",
                "ownership": "core",
                "summary": "重构内部 API 网关。",
                "actions": ["实现路由与限流模块"],
                "results": [],
                "metrics": [],
                "tech": ["Go"],
                "themes": ["API 网关"],
            },
        }
        self.fake = FakeLLM(extract=extract)
        notes = self.ws_dir / "notes2.md"
        notes.write_text("在丙公司做了网关重构。", encoding="utf-8")
        rc, out, err = self._run_with_fake(["add", str(notes), "--yes"])
        self.assertEqual(rc, 0, err)
        self.assertIn("同时新增工作经历", out)
        me, errors, _ = load_me(Workspace(self.ws_dir))
        self.assertIn("gamma", [e["id"] for e in me["experiences"]])
        self.assertEqual(errors, [])
        rc, out, err = run_cli(["check"])
        self.assertEqual(rc, 0, out)

    def test_add_notes_requires_model_config(self):
        self._write_profile()
        for key in (ENV_BASE_URL, ENV_MODEL, ENV_API_KEY):
            os.environ.pop(key, None)
        notes = self.ws_dir / "notes.md"
        notes.write_text("负责一个项目。", encoding="utf-8")
        rc, out, err = run_cli(["add", str(notes), "--yes"])
        self.assertEqual(rc, 1)
        self.assertIn("mdresume connect", err)

    def test_match_command_writes_report(self):
        self._write_profile()
        rc, out, err = self._run_with_fake(["match", "jd.txt", "-o", "report.md"])
        self.assertEqual(rc, 0, err)
        self.assertIn("匹配报告已保存", out)
        text = (self.ws_dir / "report.md").read_text(encoding="utf-8")
        self.assertIn("R1", text)
        self.assertIn("Rust 开发经验", text)
        self.assertEqual(len(self.fake.calls), 2)
        self.assertEqual([c["purpose"] for c in self.fake.calls], ["fast", "fast"])

    def test_match_requires_config_or_files(self):
        self._write_profile()
        rc, out, err = run_cli(["match", "missing.txt"])
        self.assertEqual(rc, 1)
        self.assertIn("找不到 JD", err)
        for key in (ENV_BASE_URL, ENV_MODEL, ENV_API_KEY):
            os.environ.pop(key, None)
        rc, out, err = run_cli(["match", "jd.txt"])
        self.assertEqual(rc, 1)
        self.assertIn("mdresume connect", err)

    def test_tailor_command_end_to_end_without_pdf(self):
        self._write_profile()
        rc, out, err = self._run_with_fake(["tailor", "jd.txt", "--out", "app", "--no-pdf", "--pages", "2"])
        self.assertEqual(rc, 0, err)
        app = self.ws_dir / "app"
        self.assertIn("输出目录", out)
        self.assertIn("审计结果：0 个错误，0 个警告", out)
        self.assertTrue((app / "resume.md").is_file())
        self.assertFalse((app / "resume.pdf").exists())
        text = (app / "resume.md").read_text(encoding="utf-8")
        self.assertIn("# 林舟", text)
        self.assertIn("## 个人优势", text)
        self.assertIn("llm-proxy", text)
        self.assertIn("## 个人技能", text)
        self.assertNotIn("Rust", text)
        self.assertNotIn("9 年", text)
        audit = json.loads((app / "audit.json").read_text(encoding="utf-8"))
        self.assertTrue(audit["semantic"]["checked"])
        self.assertEqual(audit["summary"]["errors"], 0)
        self.assertTrue((app / "audit.md").is_file())

        # 修改 draft 后重新审计应返回非零
        draft = json.loads((app / "draft.json").read_text(encoding="utf-8"))
        draft["bullets"][0]["text"] = "主导调度器，吞吐提升 999%。"
        (app / "draft.json").write_text(json.dumps(draft, ensure_ascii=False), encoding="utf-8")
        rc, out, err = run_cli(["audit", "app", "--no-llm"])
        self.assertEqual(rc, 1, out)
        self.assertIn("999%", out)
        self.assertIn("语义核查：未执行", out)
        report = (app / "audit.md").read_text(encoding="utf-8")
        self.assertIn("999%", report)

    def test_tailor_command_semantic_error_returns_1(self):
        self._write_profile()
        self.fake = FakeLLM(semantic=lambda item_id: "unsupported" if item_id == "bullet-1" else "supported")
        rc, out, err = self._run_with_fake(["tailor", "jd.txt", "--out", "app-bad", "--no-pdf"])
        self.assertEqual(rc, 1)
        self.assertIn("语义核查认为缺乏依据", out)
        audit = json.loads((self.ws_dir / "app-bad" / "audit.json").read_text(encoding="utf-8"))
        self.assertEqual(audit["summary"]["errors"], 1)

    def test_tailor_unknown_project_or_bad_source_retries_then_fails(self):
        self._write_profile()
        bad_draft = copy.deepcopy(SAMPLE_DRAFT)
        bad_draft["bullets"][0]["sources"] = ["a99"]
        self.fake = FakeLLM(draft=bad_draft)
        rc, out, err = self._run_with_fake(["tailor", "jd.txt", "--out", "app-retry", "--no-pdf"])
        # FakeLLM 模拟 LLMClient.chat_json：validator 失败后最终抛 LLMError（MdResumeError 子类）
        self.assertEqual(rc, 1)
        self.assertIn("a99", err)
        self.assertFalse((self.ws_dir / "app-retry" / "resume.md").exists())

    def test_tailor_default_output_directory(self):
        self._write_profile()
        rc, out, err = self._run_with_fake(["tailor", "jd.txt", "--no-pdf"])
        self.assertEqual(rc, 0, err)
        apps = self.ws_dir / "applications"
        dirs = [p for p in apps.iterdir() if p.is_dir()]
        self.assertEqual(len(dirs), 1)
        self.assertTrue(dirs[0].name.startswith("示例科技-平台工程高级工程师-"))
        self.assertIn("输出目录", out)


@unittest.skipUnless(HAS_YAML, "需要可选依赖 PyYAML")
class ProjectLifecycleTests(unittest.TestCase):
    def setUp(self):
        self._env = snapshot_env()
        clear_profile_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self._cwd = os.getcwd()
        os.environ["MDRESUME_CONFIG_DIR"] = str(self.dir / "config")

    def tearDown(self):
        os.chdir(self._cwd)
        restore_env(self._env)
        self.tmp.cleanup()

    def _populate(self, ws):
        save_me(ws, sample_me())
        save_projects(ws, sample_projects())

    def _valid_manifest(self, name="x", version=None):
        return json.dumps(
            {
                "format": WORKSPACE_FORMAT,
                "version": WORKSPACE_FORMAT_VERSION if version is None else version,
                "name": name,
                "created_at": "2026-12-16T00:00:00",
                "mdresume_version": "0.2.1",
            },
            ensure_ascii=False,
        )

    def test_create_workspace_and_discovery(self):
        ws = create_workspace("my-resume", self.dir / "proj")
        self.assertEqual(ws.workspace_name, "my-resume")
        self.assertFalse(ws.legacy)
        for name in ("mdresume.json", "me.yaml", "projects.yaml", ".gitignore"):
            self.assertTrue((ws.root / name).is_file(), name)
        self.assertTrue(ws.applications_dir.is_dir())
        manifest = read_workspace_manifest(ws.root)
        self.assertEqual(manifest["format"], WORKSPACE_FORMAT)
        self.assertEqual(manifest["version"], WORKSPACE_FORMAT_VERSION)
        self.assertEqual(manifest["name"], "my-resume")
        self.assertIn("created_at", manifest)
        me, errors, _ = load_me(ws)
        self.assertEqual(me["experiences"], [])
        self.assertEqual(errors, ["me.basics.name 不能为空（姓名）"])
        projects, perrors, _ = load_projects(ws, me)
        self.assertEqual((projects, perrors), ([], []))

        nested = ws.root / "applications" / "deep"
        nested.mkdir(parents=True)
        found = discover_workspace(nested)
        self.assertEqual(found.root, ws.root)
        self.assertEqual(found.workspace_name, "my-resume")
        self.assertFalse(found.legacy)
        # 默认目录名等于工程名
        os.chdir(self.dir)
        ws2 = create_workspace("默认名")
        self.assertEqual(ws2.root, (self.dir / "默认名").resolve())
        self.assertEqual(discover_workspace(ws2.root).workspace_name, "默认名")

    def test_create_workspace_refuses_existing_or_bad_name(self):
        create_workspace("demo", self.dir / "exists")
        with self.assertRaises(MdResumeError):
            create_workspace("demo", self.dir / "exists")
        not_a_dir = self.dir / "file.txt"
        not_a_dir.write_text("x", encoding="utf-8")
        with self.assertRaises(MdResumeError):
            create_workspace("demo", not_a_dir)
        for bad in ("", "  ", "a/b", "a\\b", ".."):
            with self.assertRaises(MdResumeError):
                create_workspace(bad, self.dir / "bad-target")
        # 已存在的空目录可以使用
        empty = self.dir / "empty"
        empty.mkdir()
        ws = create_workspace("demo", empty)
        self.assertTrue((ws.root / "mdresume.json").is_file())

    def test_startworkspace_cli_and_outside_project_errors(self):
        os.chdir(self.dir)
        for argv in (["check"], ["list"], ["pack"], ["edit"], ["info"]):
            rc, out, err = run_cli(argv)
            self.assertEqual(rc, 1, argv)
            self.assertIn("startworkspace", err)
            self.assertIn("mdresume 工程", err)
        rc, out, err = run_cli(["startworkspace", "my-resume"])
        self.assertEqual(rc, 0, err)
        self.assertIn("已创建工程：my-resume", out)
        self.assertIn("工程结构", out)
        project_dir = self.dir / "my-resume"
        self.assertTrue((project_dir / MANIFEST_NAME).is_file())
        rc, out, err = run_cli(["startworkspace", "my-resume"])
        self.assertEqual(rc, 1)
        self.assertIn("已存在", err)
        # info 可以在任意目录查看工程目录或归档
        rc, out, err = run_cli(["info", str(project_dir)])
        self.assertEqual(rc, 0, err)
        self.assertIn("工程：my-resume", out)
        self.assertIn("类型：mdresume 工程（格式 v1）", out)
        os.chdir(project_dir)
        rc, out, err = run_cli(["info"])
        self.assertEqual(rc, 0, err)
        self.assertIn("项目库：0 张项目卡", out)
        rc, out, err = run_cli(["pack", "backup.zip"])
        self.assertEqual(rc, 0, err)
        archive = project_dir / "backup.zip"
        self.assertTrue(archive.is_file())
        self.assertIn("已打包工程：my-resume", out)
        self.assertIn("mdresume unpack", out)
        rc, out, err = run_cli(["info", str(archive)])
        self.assertEqual(rc, 0, err)
        self.assertIn("归档：", out)
        self.assertIn("工程：my-resume（工程格式 v1）", out)
        self.assertIn("包含：me.yaml、projects.yaml", out)
        restore = self.dir / "restore"
        restore.mkdir()
        os.chdir(restore)
        rc, out, err = run_cli(["unpack", str(archive)])
        self.assertEqual(rc, 0, err)
        self.assertTrue((restore / "my-resume" / MANIFEST_NAME).is_file())
        self.assertIn("已读取工程：my-resume", out)
        rc, out, err = run_cli(["unpack", str(archive)])
        self.assertEqual(rc, 1)
        self.assertIn("目标目录已存在", err)

    def test_pack_and_unpack_roundtrip(self):
        ws = create_workspace("travel", self.dir / "travel")
        self._populate(ws)
        app_dir = ws.applications_dir / "demo-app"
        app_dir.mkdir()
        (app_dir / "resume.md").write_text("# 林舟\n", encoding="utf-8")
        (ws.applications_dir / "empty-dir").mkdir()
        (ws.root / ".git").mkdir()
        (ws.root / ".git" / "config").write_text("secret", encoding="utf-8")
        (ws.root / "__pycache__").mkdir()
        (ws.root / "__pycache__" / "x.pyc").write_bytes(b"pyc")
        (ws.root / ".DS_Store").write_bytes(b"junk")
        outside = self.dir / "outside.txt"
        outside.write_text("outside", encoding="utf-8")
        (ws.root / "link.txt").symlink_to(outside)

        when = datetime(2026, 12, 16, 12, 0, 0)
        expected_archive = self.dir / "travel-mdresume-20261216.zip"
        self.assertEqual(default_archive_name(ws, when), "travel-mdresume-20261216.zip")
        os.chdir(ws.root)
        result = pack_workspace(ws, when=when)
        self.assertEqual(result.archive, expected_archive.resolve())
        self.assertGreater(result.files, 0)
        self.assertIn("link.txt", result.skipped)
        with zipfile.ZipFile(result.archive) as zf:
            names = set(zf.namelist())
        self.assertIn("travel/", names)
        self.assertIn("travel/mdresume.json", names)
        self.assertIn("travel/me.yaml", names)
        self.assertIn("travel/projects.yaml", names)
        self.assertIn("travel/applications/", names)
        self.assertIn("travel/applications/empty-dir/", names)
        self.assertIn("travel/applications/demo-app/resume.md", names)
        self.assertIn("travel/.gitignore", names)
        self.assertFalse(any(".git/" in n or "__pycache__" in n or n.endswith(".pyc") or n.endswith(".DS_Store") for n in names))
        self.assertFalse(any("link.txt" in n for n in names))

        info = inspect_archive(result.archive)
        self.assertEqual(info["manifest"]["name"], "travel")
        self.assertEqual(info["top_dir"], "travel")
        self.assertTrue(info["has_me"] and info["has_projects"] and info["has_applications"])
        self.assertEqual(info["files"], result.files)

        # 解包到默认位置，并确认产物内容一致
        restore = self.dir / "restore"
        restore.mkdir()
        os.chdir(restore)
        dest = unpack_workspace(result.archive)
        self.assertEqual(dest, (restore / "travel").resolve())
        self.assertTrue((dest / "applications" / "demo-app" / "resume.md").is_file())
        self.assertTrue((dest / "applications" / "empty-dir").is_dir())
        self.assertFalse((dest / "link.txt").exists())
        self.assertEqual(
            (dest / "applications" / "demo-app" / "resume.md").read_text(encoding="utf-8"),
            "# 林舟\n",
        )
        restored = discover_workspace(dest)
        self.assertEqual(restored.workspace_name, "travel")
        self.assertFalse(restored.legacy)
        me, errors, _ = load_me(restored)
        projects, perrors, _ = load_projects(restored, me)
        self.assertEqual((errors, perrors), ([], []))
        self.assertEqual(len(projects), 3)
        self.assertEqual(me["basics"]["name"], "林舟")
        # 解包后的工程可以直接继续操作
        os.chdir(dest)
        rc, out, err = run_cli(["list", "--json"])
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(json.loads(out)), 3)
        rc, out, err = run_cli(["check"])
        self.assertEqual(rc, 0, out)
        # 解包后的子目录里也能通过向上查找找到工程
        sub = dest / "applications" / "demo-app"
        os.chdir(sub)
        rc, out, err = run_cli(["pack", str(self.dir / "archives" / "again.zip")])
        self.assertEqual(rc, 0, err)
        self.assertTrue((self.dir / "archives" / "again.zip").is_file())

        # 覆盖解压到已存在目录应失败；显式指定新目录可以
        with self.assertRaises(MdResumeError):
            unpack_workspace(result.archive, dest)
        dest2 = unpack_workspace(result.archive, self.dir / "restored-explicit")
        self.assertTrue((dest2 / MANIFEST_NAME).is_file())

    def test_pack_output_path_forms(self):
        ws = create_workspace("forms", self.dir / "forms")
        self._populate(ws)
        os.chdir(ws.root)
        out_file = pack_workspace(ws, self.dir / "backups" / "custom.zip", when=datetime(2026, 1, 2))
        self.assertEqual(out_file.archive, (self.dir / "backups" / "custom.zip").resolve())
        self.assertTrue(out_file.archive.is_file())
        out_dir = pack_workspace(ws, self.dir / "packed-dir", when=datetime(2026, 1, 2))
        self.assertEqual(out_dir.archive.name, "forms-mdresume-20260102.zip")
        self.assertTrue(out_dir.archive.is_file())
        self.assertEqual(resolve_pack_output(ws, self.dir / "x.zip").name, "x.zip")
        self.assertEqual(resolve_pack_output(ws, "some-dir", datetime(2026, 1, 2)).name, "forms-mdresume-20260102.zip")

    def test_pack_legacy_workspace_injects_manifest(self):
        legacy = self.dir / "legacy"
        legacy.mkdir()
        legacy_ws = Workspace(legacy)
        save_me(legacy_ws, sample_me())
        save_projects(legacy_ws, sample_projects())
        os.chdir(legacy)
        ws = discover_workspace()
        self.assertTrue(ws.legacy)
        self.assertEqual(ws.workspace_name, "legacy")
        result = pack_workspace(ws, self.dir / "legacy.zip", when=datetime(2026, 12, 16))
        with zipfile.ZipFile(result.archive) as zf:
            names = set(zf.namelist())
            manifest = json.loads(zf.read("legacy/mdresume.json").decode("utf-8"))
        self.assertIn("legacy/me.yaml", names)
        self.assertIn("legacy/projects.yaml", names)
        self.assertEqual(manifest["format"], WORKSPACE_FORMAT)
        self.assertEqual(manifest["name"], "legacy")
        self.assertFalse((legacy / MANIFEST_NAME).exists())  # 不修改原目录
        info = inspect_archive(result.archive)
        self.assertTrue(info["has_me"] and info["has_projects"])
        dest = unpack_workspace(result.archive, self.dir / "legacy-restored")
        restored = discover_workspace(dest)
        self.assertFalse(restored.legacy)
        self.assertEqual(restored.workspace_name, "legacy")

    def test_unpack_rejects_unsafe_or_invalid_archives(self):
        def make_zip(name, entries):
            path = self.dir / name
            with zipfile.ZipFile(path, "w") as zf:
                for item in entries:
                    if isinstance(item, zipfile.ZipInfo):
                        zf.writestr(item, "target")
                    else:
                        zf.writestr(item[0], item[1])
            return path

        manifest_name = "top/mdresume.json"
        manifest = self._valid_manifest("top")
        cases = {
            "traversal.zip": [(manifest_name, manifest), ("top/../evil.txt", "x")],
            "absolute.zip": [(manifest_name, manifest), ("/tmp/mdresume-evil.txt", "x")],
            "backslash.zip": [(manifest_name, manifest), ("top\\evil.txt", "x")],
            "multiple-tops.zip": [(manifest_name, manifest), ("other/file.txt", "x")],
            "no-manifest.zip": [("top/me.yaml", "basics: {}\n")],
            "wrong-format.zip": [(manifest_name, json.dumps({"format": "other", "version": 1, "name": "x"})), ("top/me.yaml", "basics: {}\n")],
            "future-version.zip": [(manifest_name, self._valid_manifest("top", version=99)), ("top/me.yaml", "basics: {}\n")],
            "bad-manifest-json.zip": [(manifest_name, "{bad json"), ("top/me.yaml", "basics: {}\n")],
            "file-at-top.zip": [(manifest_name, manifest), ("top/extra", "x"), ("top/extra/child", "y")],
        }
        for name, entries in cases.items():
            archive = make_zip(name, entries)
            dest = self.dir / ("dest-" + name.replace(".zip", ""))
            with self.assertRaises(MdResumeError, msg=name):
                unpack_workspace(archive, dest)
            self.assertFalse(dest.exists(), name)
        self.assertFalse((self.dir / "evil.txt").exists())
        self.assertFalse(Path("/tmp/mdresume-evil.txt").exists())

        # 符号链接条目
        link_info = zipfile.ZipInfo("top/link")
        link_info.external_attr = (stat.S_IFLNK | 0o777) << 16
        symlink_zip = make_zip("symlink.zip", [(manifest_name, manifest), link_info])
        with self.assertRaises(MdResumeError) as ctx:
            unpack_workspace(symlink_zip, self.dir / "dest-symlink")
        self.assertIn("符号链接", str(ctx.exception))
        self.assertFalse((self.dir / "dest-symlink").exists())

        # 不是 zip 的文件
        not_zip = self.dir / "not.zip"
        not_zip.write_text("not a zip", encoding="utf-8")
        with self.assertRaises(MdResumeError) as ctx:
            unpack_workspace(not_zip, self.dir / "dest-not-zip")
        self.assertIn("不是有效的 zip 归档", str(ctx.exception))
        with self.assertRaises(MdResumeError):
            unpack_workspace(self.dir / "missing.zip")

        # 错误的元数据版本 / 格式信息
        bad_fmt = make_zip("wrong-format-msg.zip", [(manifest_name, json.dumps({"format": "other", "version": 1, "name": "x"}))])
        with self.assertRaises(MdResumeError) as ctx:
            unpack_workspace(bad_fmt, self.dir / "dest-badfmt")
        self.assertIn("不是 mdresume 工程元数据", str(ctx.exception))
        future = make_zip("future-msg.zip", [(manifest_name, self._valid_manifest("top", version=99))])
        with self.assertRaises(MdResumeError) as ctx:
            unpack_workspace(future, self.dir / "dest-future")
        self.assertIn("更新版本", str(ctx.exception))

    def test_pack_inside_root_excludes_existing_archives(self):
        ws = create_workspace("inside", self.dir / "inside")
        self._populate(ws)
        os.chdir(ws.root)
        first = pack_workspace(ws, ws.root, when=datetime(2026, 12, 16))
        self.assertEqual(first.archive, (ws.root / "inside-mdresume-20261216.zip").resolve())
        self.assertTrue(first.archive.is_file())
        second = pack_workspace(ws, self.dir / "elsewhere.zip", when=datetime(2026, 12, 17))
        with zipfile.ZipFile(second.archive) as zf:
            names = set(zf.namelist())
        # 上一次的归档不在第二次归档里
        self.assertFalse(any(n.endswith(".zip") for n in names), names)
        self.assertTrue(first.archive.is_file())


@unittest.skipUnless(HAS_YAML, "需要可选依赖 PyYAML")
class ResumeImportTests(unittest.TestCase):
    def setUp(self):
        self._env = snapshot_env()
        clear_profile_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self._cwd = os.getcwd()
        os.environ["MDRESUME_CONFIG_DIR"] = str(self.dir / "config")
        self.ws = create_workspace("import-ws", self.dir / "import-ws")
        os.chdir(self.ws.root)

    def tearDown(self):
        os.chdir(self._cwd)
        restore_env(self._env)
        self.tmp.cleanup()

    def test_parse_period_text(self):
        self.assertEqual(_parse_period_text("2024.07 - 至今"), {"start": "2024-07", "end": "present"})
        self.assertEqual(_parse_period_text("2024年7月至今"), {"start": "2024-07", "end": "present"})
        self.assertEqual(_parse_period_text("2020/2 – 2024/6"), {"start": "2020-02", "end": "2024-06"})
        self.assertEqual(_parse_period_text("2017–2019"), {"start": "2017", "end": "2019"})
        self.assertEqual(_parse_period_text("2024-07-2025-06"), {"start": "2024-07", "end": "2025-06"})
        self.assertEqual(_parse_period_text("2024.07 - present"), {"start": "2024-07", "end": "present"})
        self.assertIsNone(_parse_period_text(""))
        self.assertEqual(_parse_period_text("不是日期"), "不是日期")
        self.assertEqual(_parse_period_text({"start": "2024", "end": "present"}), {"start": "2024", "end": "present"})

    def test_validate_imported_resume(self):
        out = validate_imported_resume(SAMPLE_IMPORTED)
        self.assertEqual(out["me"]["basics"]["name"], "林舟")
        self.assertEqual(len(out["me"]["experiences"]), 2)
        self.assertEqual([p["id"] for p in out["projects"]], ["alpha-scheduler", "oss-proxy"])
        out2 = validate_imported_resume(SAMPLE_IMPORTED)
        self.assertEqual(out2["projects"][0]["actions"][1]["ownership"], "participated")
        self.assertEqual(out2["projects"][1]["period"], {"start": "2025-01", "end": "present"})

    def test_validate_imported_resume_coerces_aliases_and_period_strings(self):
        raw = copy.deepcopy(SAMPLE_IMPORTED)
        raw["me"]["experiences"][0]["period"] = "2024.07 - 至今"
        raw["me"]["experiences"][1]["period"] = "2020年2月 – 2024年6月"
        raw["projects"][0]["kind"] = "工作项目"
        raw["projects"][0]["ownership"] = "主导"
        raw["projects"][0]["period"] = "2024.07–至今"
        raw["projects"][0]["actions"][0] = {"text": "以自研调度器替代 K8s 默认调度", "ownership": "负责"}
        raw["projects"][1]["kind"] = "个人项目"
        raw["projects"][1]["ownership"] = "负责"
        raw["projects"][1]["period"] = "2025/1 - 至今"
        out = validate_imported_resume(raw)
        self.assertEqual(out["me"]["experiences"][0]["period"], {"start": "2024-07", "end": "present"})
        self.assertEqual(out["me"]["experiences"][1]["period"], {"start": "2020-02", "end": "2024-06"})
        self.assertEqual(out["projects"][0]["kind"], "work")
        self.assertEqual(out["projects"][0]["ownership"], "led")
        self.assertEqual(out["projects"][0]["period"], {"start": "2024-07", "end": "present"})
        self.assertEqual(out["projects"][0]["actions"][0]["ownership"], "owned")
        self.assertEqual(out["projects"][1]["kind"], "personal")
        self.assertEqual(out["projects"][1]["ownership"], "owned")
        self.assertEqual(out["projects"][1]["period"], {"start": "2025-01", "end": "present"})

    def test_validate_imported_resume_allows_missing_personal_period_with_warning(self):
        raw = copy.deepcopy(SAMPLE_IMPORTED)
        raw["projects"][1].pop("period")
        out = validate_imported_resume(raw)
        self.assertNotIn("period", out["projects"][1])
        self.assertTrue(any("没有 period" in w for w in out["warnings"]))

    def test_validate_imported_resume_errors(self):
        with self.assertRaises(ValueError):
            validate_imported_resume([])
        with self.assertRaises(ValueError):
            validate_imported_resume({"projects": []})
        raw = copy.deepcopy(SAMPLE_IMPORTED)
        raw["me"]["basics"]["name"] = ""
        with self.assertRaises(ValueError) as ctx:
            validate_imported_resume(raw)
        self.assertIn("basics.name", str(ctx.exception))
        raw = copy.deepcopy(SAMPLE_IMPORTED)
        raw["projects"][0]["experience"] = "ghost"
        with self.assertRaises(ValueError) as ctx:
            validate_imported_resume(raw)
        self.assertIn("ghost", str(ctx.exception))
        raw = copy.deepcopy(SAMPLE_IMPORTED)
        raw["projects"][1]["id"] = "alpha-scheduler"
        with self.assertRaises(ValueError) as ctx:
            validate_imported_resume(raw)
        self.assertIn("id 重复", str(ctx.exception))
        raw = copy.deepcopy(SAMPLE_IMPORTED)
        raw["projects"][0]["kind"] = "weird"
        with self.assertRaises(ValueError):
            validate_imported_resume(raw)

    def test_merge_profiles_into_empty_workspace(self):
        self.assertFalse(workspace_has_content(self.ws))
        imported = validate_imported_resume(SAMPLE_IMPORTED)
        current_me, errors, _ = load_me(self.ws, allow_missing=True)
        self.assertTrue(errors)
        merged_me, merged_projects, stats = merge_profiles(current_me, [], imported["me"], imported["projects"])
        self.assertEqual(merged_me["basics"]["name"], "林舟")
        self.assertEqual(len(merged_me["experiences"]), 2)
        self.assertEqual(len(merged_projects), 2)
        self.assertEqual(stats["projects_added"], 2)
        self.assertEqual(stats["experiences_added"], 2)
        self.assertEqual(stats["basics_filled"], 2)  # 空模板的 name 和 subtitle 都被补上
        self.assertEqual(stats["contacts_added"], 3)
        # 保存后工程算“有内容”
        save_me(self.ws, merged_me)
        save_projects(self.ws, merged_projects)
        self.assertTrue(workspace_has_content(self.ws))

    def test_merge_profiles_preserves_existing_and_adds_new(self):
        current_me = sample_me()
        current_me["basics"]["subtitle"] = "已有定位"
        current_me["basics"]["contacts"] = ["已有联系方式"]
        current_me["skills"].append({"group": "现有分组", "items": ["已有技能"]})
        current_me["experiences"] = [e for e in current_me["experiences"] if e["id"] != "beta"]
        current_projects = sample_projects()[:1]  # 已有 alpha-scheduler

        imported = copy.deepcopy(SAMPLE_IMPORTED)
        imported["me"]["basics"]["name"] = "不应覆盖的姓名"
        imported["me"]["basics"]["subtitle"] = "来自 PDF 的定位"
        imported["me"]["basics"]["contacts"] = ["lin@example.com", "138-0000-0000"]
        imported["me"]["skills"].append({"group": "现有分组", "items": ["新增技能"]})
        imported["me"]["skills"].append({"group": "云原生", "items": ["Helm"]})
        imported["me"]["honors"].append("新荣誉")
        imported["projects"].append(
            {
                "id": "new-project",
                "name": "新项目",
                "kind": "work",
                "experience": "alpha",
                "ownership": "core",
                "summary": "新增的工作项目。",
                "actions": ["完成一项新工作"],
                "results": [],
                "metrics": [],
                "tech": [],
                "themes": [],
            }
        )
        imported_norm = validate_imported_resume(imported)
        merged_me, merged_projects, stats = merge_profiles(
            current_me, current_projects, imported_norm["me"], imported_norm["projects"]
        )
        self.assertEqual(merged_me["basics"]["name"], "林舟")  # 已有非空字段不被覆盖
        self.assertEqual(merged_me["basics"]["subtitle"], "已有定位")
        self.assertIn("已有联系方式", merged_me["basics"]["contacts"])
        self.assertIn("lin@example.com", merged_me["basics"]["contacts"])
        self.assertEqual(stats["basics_filled"], 0)
        self.assertEqual(stats["experiences_added"], 1)  # beta
        self.assertEqual(stats["experiences_skipped"], 1)  # alpha 保留已有
        self.assertEqual(stats["projects_skipped"], 1)  # alpha-scheduler 已存在
        self.assertEqual(stats["projects_added"], 2)  # oss-proxy + new-project
        self.assertIn("new-project", [p["id"] for p in merged_projects])
        skill_map = {g["group"]: g["items"] for g in merged_me["skills"]}
        self.assertEqual(skill_map["现有分组"], ["已有技能", "新增技能"])
        self.assertEqual(skill_map["云原生"], ["Helm"])
        self.assertEqual(skill_map["语言"], ["Python", "Go"])
        self.assertIn("新荣誉", merged_me["honors"])
        self.assertIn("最佳新人奖", merged_me["honors"])
        self.assertEqual(stats["skills_added"], 2)  # 现有分组里的“新增技能” + 新分组“云原生”里的 Helm
        self.assertEqual(stats["honors_added"], 1)

    def test_workspace_has_content_detects_template_vs_data(self):
        self.assertFalse(workspace_has_content(self.ws))
        (self.ws.me_path).write_text("basics:\n  name: ''\neducation: []\n", encoding="utf-8")
        self.assertFalse(workspace_has_content(self.ws))
        (self.ws.me_path).write_text("basics:\n  name: 某人\n", encoding="utf-8")
        self.assertTrue(workspace_has_content(self.ws))

    def test_extract_pdf_text_from_real_example(self):
        pdf = ROOT / "examples" / "resume.pdf"
        self.assertTrue(pdf.is_file())
        text = extract_pdf_text(pdf)
        self.assertGreater(len(text), 100)
        self.assertTrue("张三" in text or "zhangsan" in text or "Python" in text, text[:200])
        # 不是 PDF
        fake = self.dir / "fake.pdf"
        fake.write_text("not a pdf", encoding="utf-8")
        with self.assertRaises(MdResumeError) as ctx:
            extract_pdf_text(fake)
        self.assertIn("不是有效的 PDF", str(ctx.exception))
        with self.assertRaises(MdResumeError):
            extract_pdf_text(self.dir / "missing.pdf")
        with self.assertRaises(MdResumeError):
            extract_pdf_text(self.dir)

    def test_extract_pdf_text_uses_pdftotext_and_cleans_output(self):
        pdf = self.dir / "sample.pdf"
        pdf.write_bytes(b"%PDF-1.4\nhello")
        completed = __import__("subprocess").CompletedProcess(
            args=[], returncode=0, stdout="  Hello Resume\r\n\r\n\r\n\r\n第二行  \r\n\r\n".encode("utf-8"), stderr=b""
        )
        with patch.object(resume_import_mod.shutil, "which", return_value="/usr/bin/pdftotext"):
            with patch.object(resume_import_mod.subprocess, "run", return_value=completed) as run_mock:
                text = extract_pdf_text(pdf)
        self.assertEqual(text, "Hello Resume\n\n第二行")
        cmd = run_mock.call_args[0][0]
        self.assertEqual(cmd[1:4], ["-layout", "-enc", "UTF-8"])
        self.assertEqual(cmd[-1], "-")

    def test_extract_pdf_text_error_paths(self):
        pdf = self.dir / "sample.pdf"
        pdf.write_bytes(b"%PDF-1.4\nhello")
        with patch.object(resume_import_mod, "_extract_with_pdftotext", return_value=("", "未找到 pdftotext")):
            with patch.object(resume_import_mod, "_extract_with_pypdf", return_value=("", "未安装 pypdf")):
                with self.assertRaises(MdResumeError) as ctx:
                    extract_pdf_text(pdf)
        self.assertIn("未找到 pdftotext", str(ctx.exception))
        self.assertIn("pypdf", str(ctx.exception))
        with patch.object(resume_import_mod, "_extract_with_pdftotext", return_value=("", "pdftotext 没有提取到文本")):
            with patch.object(resume_import_mod, "_extract_with_pypdf", return_value=("", "pypdf 没有提取到文本")):
                with self.assertRaises(MdResumeError) as ctx:
                    extract_pdf_text(pdf)
        self.assertIn("扫描件", str(ctx.exception))
        self.assertIn("OCR", str(ctx.exception))

    @unittest.skipUnless(importlib.util.find_spec("pypdf") is not None, "需要 pypdf（tailor extra）测试回退路径")
    def test_extract_pdf_text_pypdf_fallback(self):
        pdf = ROOT / "examples" / "resume.pdf"
        with patch.object(resume_import_mod, "_extract_with_pdftotext", return_value=("", "未找到 pdftotext")):
            text = extract_pdf_text(pdf)
            direct = _extract_with_pypdf(pdf)[0]
        self.assertGreater(len(text), 100)
        self.assertGreater(len(direct), 100)

    def test_backup_workspace_files(self):
        backups = backup_workspace_files(self.ws)
        names = sorted(p.name for p in backups)
        self.assertTrue(any(n.startswith("me.yaml.bak-") for n in names))
        self.assertTrue(any(n.startswith("projects.yaml.bak-") for n in names))
        self.assertEqual(len(backups), 2)
        for path in backups:
            self.assertTrue(path.is_file())


@unittest.skipUnless(HAS_YAML, "需要可选依赖 PyYAML")
class ImportCliTests(unittest.TestCase):
    def setUp(self):
        self._env = snapshot_env()
        clear_profile_env()
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self._cwd = os.getcwd()
        self.ws_dir = self.dir / "ws"
        self.ws_dir.mkdir()
        os.environ["MDRESUME_CONFIG_DIR"] = str(self.dir / "config")
        os.environ[ENV_BASE_URL] = "http://fake.local/v1"
        os.environ[ENV_MODEL] = "fake-model"
        os.environ[ENV_API_KEY] = "fake-key"
        os.chdir(self.ws_dir)
        self.ws = create_workspace("import-demo", self.ws_dir)
        os.chdir(self.ws.root)
        (self.ws.root / "resume.pdf").write_bytes(b"%PDF-1.4 fake")
        self.fake = FakeLLM()

    def tearDown(self):
        os.chdir(self._cwd)
        restore_env(self._env)
        self.tmp.cleanup()

    def _run_import(self, argv):
        with patch("mdresume.tailor.cli.LLMClient", lambda config: self.fake):
            with patch("mdresume.tailor.cli.extract_pdf_text", return_value="林舟 的简历文本"):
                return run_cli(argv)

    def test_import_into_fresh_workspace(self):
        rc, out, err = self._run_import(["import", "resume.pdf", "--yes"])
        self.assertEqual(rc, 0, err)
        self.assertIn("已从简历 PDF 提取", out)
        self.assertIn("提取结果预览：合并进当前工程", out)
        self.assertIn("alpha-scheduler", out)
        self.assertIn("已写入个人资料", out)
        self.assertEqual(len(self.fake.calls), 1)
        self.assertIn("简历信息提取助手", self.fake.calls[0]["system"])
        self.assertIn("林舟 的简历文本", self.fake.calls[0]["user"])
        # 备份了空模板
        backups = list(self.ws.root.glob("me.yaml.bak-*"))
        self.assertEqual(len(backups), 1)
        rc, out, err = run_cli(["check"])
        self.assertEqual(rc, 0, out)
        rc, out, err = run_cli(["list", "--json"])
        self.assertEqual([p["id"] for p in json.loads(out)], ["alpha-scheduler", "oss-proxy"])
        me, errors, _ = load_me(discover_workspace(self.ws.root))
        self.assertEqual(errors, [])
        self.assertEqual(me["basics"]["name"], "林舟")

    def test_import_requires_yes_in_noninteractive(self):
        rc, out, err = self._run_import(["import", "resume.pdf"])
        self.assertEqual(rc, 1)
        self.assertIn("--yes", err)
        # 已调用模型得到预览，但尚未写入
        me, errors, _ = load_me(self.ws, allow_missing=True)
        self.assertTrue(errors)
        self.assertFalse(workspace_has_content(self.ws))

    def test_import_merge_then_replace(self):
        rc, out, err = self._run_import(["import", "resume.pdf", "--yes"])
        self.assertEqual(rc, 0, err)
        # 再次导入：合并模式不重复添加
        rc, out, err = self._run_import(["import", "resume.pdf", "--yes"])
        self.assertEqual(rc, 0, err)
        self.assertIn("跳过重复经历 2 段、重复项目 2 张", out)
        rc, out, err = run_cli(["list", "--json"])
        self.assertEqual(len(json.loads(out)), 2)
        me, errors, _ = load_me(self.ws)
        self.assertEqual(len(me["experiences"]), 2)
        # 先在工程里加入额外内容，再 --replace 覆盖
        me["basics"]["name"] = "旧名字"
        save_me(self.ws, me)
        save_projects(self.ws, sample_projects()[:1] + [dict(sample_projects()[2], id="extra-project")])
        backups_before = len(list(self.ws.root.glob("me.yaml.bak-*")))
        self.fake = FakeLLM()
        rc, out, err = self._run_import(["import", "resume.pdf", "--replace", "--yes"])
        self.assertEqual(rc, 0, err)
        self.assertIn("覆盖写入当前工程", out)
        self.assertIn("已备份原文件", out)
        self.assertGreater(len(list(self.ws.root.glob("me.yaml.bak-*"))), backups_before)
        me, errors, _ = load_me(self.ws)
        self.assertEqual(me["basics"]["name"], "林舟")
        rc, out, err = run_cli(["list", "--json"])
        ids = [p["id"] for p in json.loads(out)]
        self.assertEqual(ids, ["alpha-scheduler", "oss-proxy"])

    def test_import_merge_keeps_existing_name_and_adds_new_project(self):
        rc, out, err = self._run_import(["import", "resume.pdf", "--yes"])
        self.assertEqual(rc, 0, err)
        me, _, _ = load_me(self.ws)
        me["basics"]["name"] = "已有姓名"
        save_me(self.ws, me)
        imported = copy.deepcopy(SAMPLE_IMPORTED)
        imported["projects"].append(
            {
                "id": "new-imported",
                "name": "新导入项目",
                "kind": "work",
                "experience": "alpha",
                "ownership": "core",
                "summary": "新增导入的项目。",
                "actions": ["新增一条真实动作"],
                "results": [],
                "metrics": [],
                "tech": [],
                "themes": [],
            }
        )
        self.fake = FakeLLM(imported=imported)
        rc, out, err = self._run_import(["import", "resume.pdf", "--yes"])
        self.assertEqual(rc, 0, err)
        self.assertIn("新增经历 0 段、项目 1 张", out)
        self.assertIn("跳过重复经历 2 段、重复项目 2 张", out)
        me, _, _ = load_me(self.ws)
        self.assertEqual(me["basics"]["name"], "已有姓名")
        rc, out, err = run_cli(["list", "--json"])
        self.assertIn("new-imported", [p["id"] for p in json.loads(out)])

    def test_import_requires_workspace_and_model(self):
        os.chdir(self.dir)
        with patch("mdresume.tailor.cli.LLMClient", lambda config: self.fake):
            with patch("mdresume.tailor.cli.extract_pdf_text", return_value="text"):
                rc, out, err = run_cli(["import", str(self.ws.root / "resume.pdf"), "--yes"])
        self.assertEqual(rc, 1)
        self.assertIn("startworkspace", err)

        os.chdir(self.ws.root)
        for key in (ENV_BASE_URL, ENV_MODEL, ENV_API_KEY):
            os.environ.pop(key, None)
        rc, out, err = run_cli(["import", "resume.pdf", "--yes"])
        self.assertEqual(rc, 1)
        self.assertIn("mdresume connect", err)

    def test_import_refuses_merge_when_existing_project_invalid(self):
        # 写入一个校验失败的 projects.yaml，确认默认合并前会拒绝
        self.ws.me_path.write_text("basics:\n  name: 林舟\n", encoding="utf-8")
        self.ws.projects_path.write_text(
            "projects:\n  - id: bad\n    name: x\n    kind: work\n    experience: ghost\n    summary: s\n    actions: [a]\n",
            encoding="utf-8",
        )
        rc, out, err = self._run_import(["import", "resume.pdf", "--yes"])
        self.assertEqual(rc, 1)
        self.assertIn("无法安全合并", err)
        self.assertEqual(len(self.fake.calls), 0)  # 没调用模型
        # --replace 可以覆盖
        self.fake = FakeLLM()
        rc, out, err = self._run_import(["import", "resume.pdf", "--replace", "--yes"])
        self.assertEqual(rc, 0, err)
        self.assertEqual(run_cli(["check"])[0], 0)


if __name__ == "__main__":
    unittest.main()
