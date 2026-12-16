"""本地工程：mdresume.json 元数据、me.yaml、projects.yaml 与 applications/ 的读写和定位。

工程（workspace）是一个人的完整简历资料目录；项目（project）是工程里 projects.yaml 中的一张项目卡。
"""

from __future__ import annotations

import json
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

MANIFEST_NAME = "mdresume.json"
WORKSPACE_FORMAT = "mdresume-workspace"
WORKSPACE_FORMAT_VERSION = 1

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
  # - id: acme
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
    workspace_name: str = ""
    legacy: bool = False
    located: bool = True

    @property
    def manifest_path(self) -> Path:
        return self.root / MANIFEST_NAME

    @property
    def me_path(self) -> Path:
        return self.root / "me.yaml"

    @property
    def projects_path(self) -> Path:
        return self.root / "projects.yaml"

    @property
    def applications_dir(self) -> Path:
        return self.root / "applications"

    @property
    def display_name(self) -> str:
        return self.workspace_name or self.root.name


def validate_workspace_manifest(data: Any, source: str = MANIFEST_NAME) -> dict[str, Any]:
    """校验 mdresume.json（工程元数据）的内容；不合法时抛 MdResumeError。"""
    if not isinstance(data, dict):
        raise MdResumeError(f"工程元数据格式错误（应为 JSON 对象）：{source}")
    fmt = data.get("format")
    if fmt != WORKSPACE_FORMAT:
        raise MdResumeError(f"不是 mdresume 工程元数据（format 应为 {WORKSPACE_FORMAT}）：{source}")
    version = data.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise MdResumeError(f"工程元数据的 version 非法：{source}")
    if version > WORKSPACE_FORMAT_VERSION:
        raise MdResumeError(
            f"工程由更新版本的 mdresume 创建（工程格式 v{version}，当前支持 v{WORKSPACE_FORMAT_VERSION}）：{source}；请先升级 mdresume"
        )
    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        raise MdResumeError(f"工程元数据缺少 name：{source}")
    out = dict(data)
    out["name"] = name.strip()
    return out


def read_workspace_manifest(root: str | os.PathLike[str], *, required: bool = True) -> dict[str, Any] | None:
    """读取工程根目录下的 mdresume.json；不存在时按 required 返回 None 或报错。"""
    path = Path(root).expanduser()
    if path.is_dir() or not path.suffix:
        path = path / MANIFEST_NAME
    if not path.exists():
        if required:
            raise MdResumeError(f"找不到工程元数据：{path}")
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except UnicodeDecodeError as exc:
        raise MdResumeError(f"无法以 UTF-8 读取工程元数据：{path}") from exc
    except json.JSONDecodeError as exc:
        raise MdResumeError(f"工程元数据不是合法 JSON：{path}：{exc}") from exc
    except OSError as exc:
        raise MdResumeError(f"读取工程元数据失败：{path}：{exc}") from exc
    return validate_workspace_manifest(data, str(path))


def _detect_workspace(root: Path, *, located: bool = True) -> Workspace:
    manifest = read_workspace_manifest(root, required=False)
    if manifest is not None:
        return Workspace(root, manifest["name"], False, located)
    if (root / "projects.yaml").is_file() or (root / "me.yaml").is_file():
        return Workspace(root, root.name, True, located)
    return Workspace(root, root.name, True, located)


def discover_workspace(start: str | os.PathLike[str] | None = None, *, required: bool = True) -> Workspace:
    """定位当前工程：MDRESUME_WORKSPACE > 向上查找 mdresume.json > 兼容旧版 me.yaml / projects.yaml。

    找不到工程时：required=True 抛出带操作指引的错误；required=False 返回 located=False 的目录。
    """
    env = os.environ.get("MDRESUME_WORKSPACE")
    if env:
        root = Path(env).expanduser().resolve()
        if not root.exists() or not root.is_dir():
            raise MdResumeError(f"MDRESUME_WORKSPACE 指向的目录不存在：{root}")
        return _detect_workspace(root)

    base = Path(start).expanduser().resolve() if start is not None else Path.cwd()
    if base.is_file():
        base = base.parent
    for candidate in (base, *base.parents):
        if (candidate / MANIFEST_NAME).exists():
            meta = read_workspace_manifest(candidate, required=True)
            assert meta is not None
            return Workspace(candidate, meta["name"], False, True)
        if (candidate / "projects.yaml").is_file() or (candidate / "me.yaml").is_file():
            return Workspace(candidate, candidate.name, True, True)

    if required:
        raise MdResumeError(
            "当前目录不在 mdresume 工程中。\n"
            "  新建工程：mdresume startworkspace <工程名> && cd <工程名>\n"
            "  读取已打包工程：mdresume unpack <归档.zip>"
        )
    return Workspace(base, base.name, True, False)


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
