"""本地工作目录：me.yaml、projects.yaml 与 applications/ 的读写。"""

from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from ..errors import MdResumeError
from .schema import (
    empty_me,
    normalize_me,
    normalize_projects,
)

PROJECTS_HEADER = """# mdresume 项目库
# 每张项目卡记录事实：背景、动作、结果、指标、技术与方向标签。
# 可用 `mdresume add` 添加，或直接按 examples/tailor/projects.yaml 的格式编辑。
"""

ME_HEADER = """# mdresume 个人资料：基本信息、教育背景、工作经历、技能与荣誉
# 项目卡放在同目录的 projects.yaml 中，通过 experience 字段引用这里的经历 id。
"""

ME_TEMPLATE = """# mdresume 个人资料：基本信息、教育背景、工作经历、技能与荣誉
# 项目卡放在同目录的 projects.yaml 中，通过 experience 字段引用这里的经历 id。
basics:
  name: ""
  subtitle: ""
  contacts: []

education: []
  # - school: 某大学
  #   location: 城市
  #   degree: 计算机科学硕士
  #   period: 2017–2019

experiences: []
  # - id: nio
  #   company: 某公司
  #   unit: 某部门 / 某平台
  #   role: 高级工程师
  #   location: 北京
  #   period: { start: "2024-07", end: present }
  #   overview: []
  #   metrics: []

skills: []
  # - group: 语言与框架
  #   items: [Python, FastAPI, React]

honors: []
"""


@dataclass(frozen=True)
class Workspace:
    root: Path

    @property
    def me_path(self) -> Path:
        return self.root / "me.yaml"

    @property
    def projects_path(self) -> Path:
        return self.root / "projects.yaml"

    @property
    def applications_dir(self) -> Path:
        return self.root / "applications"


def discover_workspace(start: str | os.PathLike[str] | None = None) -> Workspace:
    """定位工作目录：MDRESUME_WORKSPACE > 从当前目录向上找 me.yaml / projects.yaml > 当前目录。"""
    env = os.environ.get("MDRESUME_WORKSPACE")
    if env:
        return Workspace(Path(env).expanduser().resolve())
    base = Path(start).expanduser().resolve() if start is not None else Path.cwd()
    if base.is_file():
        base = base.parent
    for candidate in (base, *base.parents):
        if (candidate / "projects.yaml").is_file() or (candidate / "me.yaml").is_file():
            return Workspace(candidate)
    return Workspace(base)


def _read_yaml(path: Path) -> Any:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise MdResumeError(f"无法以 UTF-8 读取 {path}") from exc
    except OSError as exc:
        raise MdResumeError(f"读取 {path} 失败：{exc}") from exc
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f"（第 {mark.line + 1} 行）" if mark is not None else ""
        problem = getattr(exc, "problem", None) or str(exc)
        raise MdResumeError(f"YAML 解析失败：{path}{where}：{problem}") from exc


def read_raw_yaml(path: Path) -> Any:
    """读取任意 YAML 文件（不存在时返回 None）。"""
    if not path.exists():
        return None
    return _read_yaml(path)


def append_experience(workspace: Workspace, experience: dict[str, Any]) -> Path:
    """把一条新经历追加进 me.yaml，保留文件里其他原始内容（不做整体重写）。"""
    raw = read_raw_yaml(workspace.me_path) if workspace.me_path.exists() else None
    if raw is None:
        raw = {
            "basics": {"name": "", "subtitle": "", "contacts": []},
            "education": [],
            "experiences": [],
            "skills": [],
            "honors": [],
        }
    if not isinstance(raw, dict):
        raise MdResumeError(f"{workspace.me_path} 顶层不是映射，无法追加经历")
    experiences = raw.get("experiences")
    if experiences is None:
        experiences = []
        raw["experiences"] = experiences
    if not isinstance(experiences, list):
        raise MdResumeError(f"{workspace.me_path} 的 experiences 不是列表，无法追加经历")
    experiences.append(experience)
    atomic_write_text(workspace.me_path, _dump_yaml(raw, ME_HEADER))
    return workspace.me_path


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _dump_yaml(data: Any, header: str = "") -> str:
    body = yaml.safe_dump(data, allow_unicode=True, sort_keys=False, default_flow_style=False, width=1000)
    return (header + body) if header else body


def load_me(workspace: Workspace, *, allow_missing: bool = False) -> tuple[dict[str, Any], list[str], list[str]]:
    """读取并规范化 me.yaml，返回 (me, errors, warnings)。"""
    path = workspace.me_path
    if not path.exists():
        if allow_missing:
            return empty_me(), [], []
        return empty_me(), [f"找不到 {path}（可运行 mdresume edit me 创建并填写）"], []
    raw = _read_yaml(path)
    return normalize_me(raw)


def load_projects(
    workspace: Workspace,
    me: dict[str, Any],
    *,
    allow_missing: bool = False,
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """读取并规范化 projects.yaml，返回 (projects, errors, warnings)。"""
    path = workspace.projects_path
    if not path.exists():
        if allow_missing:
            return [], [], []
        return [], [f"找不到 {path}（可运行 mdresume add 添加项目）"], []
    raw = _read_yaml(path)
    return normalize_projects(raw, me.get("experiences", []))


def save_me(workspace: Workspace, me: dict[str, Any]) -> Path:
    atomic_write_text(workspace.me_path, _dump_yaml(me, ME_HEADER))
    return workspace.me_path


def save_projects(workspace: Workspace, projects: list[dict[str, Any]]) -> Path:
    atomic_write_text(workspace.projects_path, _dump_yaml({"projects": projects}, PROJECTS_HEADER))
    return workspace.projects_path


def ensure_me_file(workspace: Workspace) -> Path:
    if not workspace.me_path.exists():
        atomic_write_text(workspace.me_path, ME_TEMPLATE)
    return workspace.me_path


def ensure_projects_file(workspace: Workspace) -> Path:
    if not workspace.projects_path.exists():
        save_projects(workspace, [])
    return workspace.projects_path


def slugify(text: str, *, fallback: str = "item") -> str:
    """生成适合文件名/ID 的片段，保留中文和字母数字。"""
    raw = str(text or "").strip().lower()
    raw = re.sub(r"[^\w\u4e00-\u9fff-]+", "-", raw, flags=re.UNICODE)
    raw = re.sub(r"[-_]{2,}", "-", raw).strip("-_")
    return raw or fallback


def unique_directory(base: Path, stem: str) -> Path:
    stem = slugify(stem, fallback="application")[:80].strip("-") or "application"
    candidate = base / stem
    index = 2
    while candidate.exists():
        candidate = base / f"{stem}-{index}"
        index += 1
    return candidate


def dump_project_card(project: dict[str, Any]) -> str:
    """用于预览/复制单张项目卡的 YAML 文本（列表形式，可直接追加进 projects.yaml）。"""
    return yaml.safe_dump([project], allow_unicode=True, sort_keys=False, default_flow_style=False, width=1000)


def dump_yaml(data: Any, header: str = "") -> str:
    return _dump_yaml(data, header)
