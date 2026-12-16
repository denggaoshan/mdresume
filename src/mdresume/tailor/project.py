"""工程生命周期：创建工程、打包、读取归档、查看工程信息。

一个人的简历信息就是一个工程（workspace）目录；工程里的 projects.yaml 才放“项目卡”：

    my-resume/
      mdresume.json    # 工程元数据与格式版本
      me.yaml          # 基本信息、教育、经历、技能、荣誉
      projects.yaml    # 项目库
      applications/    # tailor 生成结果
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

from .. import __version__
from ..errors import MdResumeError
from .config import load_llm_config
from .storage import (
    MANIFEST_NAME,
    ME_TEMPLATE,
    PROJECTS_HEADER,
    WORKSPACE_FORMAT,
    WORKSPACE_FORMAT_VERSION,
    Workspace,
    atomic_write_text,
    discover_workspace,
    load_me,
    load_projects,
    read_workspace_manifest,
    slugify,
    validate_workspace_manifest,
)

WORKSPACE_GITIGNORE = """.DS_Store
__pycache__/
*.pyc
*.pyo
*.mdresume.zip
*-mdresume-*.zip
"""

EXCLUDED_DIRS = {".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".venv", "venv"}
EXCLUDED_FILES = {".DS_Store", "Thumbs.db"}
EXCLUDED_SUFFIXES = (".pyc", ".pyo", ".mdresume.zip")
_EXCLUDED_ARCHIVE_RE = re.compile(r"(?:-mdresume-\d{8})?\.mdresume\.zip$|-mdresume-\d{8}\.zip$", re.I)
MAX_ARCHIVE_FILES = 20000
MAX_ARCHIVE_BYTES = 512 * 1024 * 1024


def _is_excluded_file(name: str) -> bool:
    return name in EXCLUDED_FILES or name.endswith(EXCLUDED_SUFFIXES) or bool(_EXCLUDED_ARCHIVE_RE.search(name))


@dataclass(frozen=True)
class PackResult:
    archive: Path
    files: int
    dirs: int
    size_bytes: int
    skipped: list[str]


def _now_iso(when: datetime | None = None) -> str:
    return (when or datetime.now()).isoformat(timespec="seconds")


def new_manifest(name: str, when: datetime | None = None) -> dict[str, Any]:
    return {
        "format": WORKSPACE_FORMAT,
        "version": WORKSPACE_FORMAT_VERSION,
        "name": name.strip(),
        "created_at": _now_iso(when),
        "mdresume_version": __version__,
    }


def _manifest_text(manifest: dict[str, Any]) -> str:
    return json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"


def validate_workspace_name(name: str) -> str:
    cleaned = str(name or "").strip()
    if not cleaned:
        raise MdResumeError("工程名不能为空")
    if cleaned in (".", "..") or "/" in cleaned or "\\" in cleaned:
        raise MdResumeError(f"工程名不能包含路径分隔符：{name!r}")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        raise MdResumeError("工程名不能包含控制字符")
    return cleaned


def create_workspace(name: str, directory: str | os.PathLike[str] | None = None) -> Workspace:
    """创建一个新工程目录（类似 scrapy startproject，但这里叫“工程”，简历里的条目叫“项目”）。"""
    name = validate_workspace_name(name)
    default_dir = Path(name)
    target = Path(directory).expanduser() if directory is not None else default_dir
    if target.exists():
        if not target.is_dir():
            raise MdResumeError(f"目标路径已存在且不是目录：{target}")
        if any(target.iterdir()):
            raise MdResumeError(f"目标目录已存在且不为空：{target}")
    target.mkdir(parents=True, exist_ok=True)
    root = target.resolve()

    manifest = new_manifest(name)
    atomic_write_text(root / MANIFEST_NAME, _manifest_text(manifest))
    atomic_write_text(root / "me.yaml", ME_TEMPLATE)
    atomic_write_text(root / "projects.yaml", PROJECTS_HEADER + "projects: []\n")
    gitignore = root / ".gitignore"
    if not gitignore.exists():
        atomic_write_text(gitignore, WORKSPACE_GITIGNORE)
    (root / "applications").mkdir(exist_ok=True)
    return Workspace(root=root, workspace_name=name, legacy=False, located=True)


# --------------------------------------------------------------------------
# 打包 / 解包
# --------------------------------------------------------------------------


def default_archive_name(workspace: Workspace, when: datetime | None = None) -> str:
    stem = slugify(workspace.display_name, fallback="mdresume-project")
    return f"{stem}-mdresume-{(when or datetime.now()).strftime('%Y%m%d')}.zip"


def resolve_pack_output(
    workspace: Workspace,
    output: str | os.PathLike[str] | None = None,
    when: datetime | None = None,
) -> Path:
    """output 为 None 时放工程父目录；以 .zip 结尾视为文件；其余视为目录。"""
    default_name = default_archive_name(workspace, when)
    if output is None:
        return workspace.root.parent / default_name
    raw = str(output)
    path = Path(raw).expanduser()
    if path.exists() and path.is_file():
        if path.suffix.lower() == ".zip":
            return path
        raise MdResumeError(f"输出路径已存在且不是 .zip 文件：{path}")
    if raw.endswith(("/", os.sep)) or path.suffix.lower() != ".zip":
        return path / default_name
    return path


def _archive_top_name(workspace: Workspace) -> str:
    top = re.sub(r"[\\/]+", "-", workspace.root.name).strip()
    return top or "mdresume-project"


def pack_workspace(
    workspace: Workspace,
    output: str | os.PathLike[str] | None = None,
    *,
    when: datetime | None = None,
) -> PackResult:
    """把整个工程目录打包成 zip：顶层是工程目录名，包含 me.yaml、projects.yaml、applications/ 等。"""
    root = workspace.root.resolve()
    if not workspace.located or not root.is_dir():
        raise MdResumeError("当前目录不在 mdresume 工程中，无法打包")
    archive = resolve_pack_output(workspace, output, when)
    archive = archive.expanduser()
    if archive.exists() and archive.is_dir():
        raise MdResumeError(f"归档路径是目录：{archive}")
    archive.parent.mkdir(parents=True, exist_ok=True)
    archive = archive.parent.resolve() / archive.name
    top = _archive_top_name(workspace)

    # 没有 mdresume.json 的旧版工作目录：只在归档里补一份，不改动原目录
    injected_manifest: str | None = None
    if not (root / MANIFEST_NAME).exists():
        injected_manifest = _manifest_text(new_manifest(workspace.display_name, when))

    fd, tmp_name = tempfile.mkstemp(prefix=".mdresume-pack-", suffix=".tmp", dir=str(archive.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    files = 0
    dirs = 0
    skipped: list[str] = []
    excluded_paths = {archive.resolve(), tmp_path.resolve()}
    try:
        with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
            zf.writestr(f"{top}/", b"")
            dirs += 1
            for current, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
                cur = Path(current)
                rel_dir = cur.relative_to(root)
                kept_dirs: list[str] = []
                for dirname in sorted(dirnames):
                    dir_path = cur / dirname
                    rel = (rel_dir / dirname).as_posix() if rel_dir != Path(".") else dirname
                    if dir_path.is_symlink():
                        skipped.append(rel)
                        continue
                    if dirname in EXCLUDED_DIRS:
                        continue
                    kept_dirs.append(dirname)
                dirnames[:] = kept_dirs
                for dirname in kept_dirs:
                    rel = (rel_dir / dirname).as_posix() if rel_dir != Path(".") else dirname
                    zf.writestr(f"{top}/{rel}/", b"")
                    dirs += 1
                for filename in sorted(filenames):
                    file_path = cur / filename
                    rel_path = rel_dir / filename if rel_dir != Path(".") else Path(filename)
                    rel = rel_path.as_posix()
                    if file_path.is_symlink():
                        skipped.append(rel)
                        continue
                    if _is_excluded_file(filename):
                        continue
                    if not file_path.is_file() or file_path.resolve() in excluded_paths:
                        continue
                    zf.write(file_path, f"{top}/{rel}")
                    files += 1
            if injected_manifest is not None:
                zf.writestr(f"{top}/{MANIFEST_NAME}", injected_manifest)
                files += 1
        os.replace(tmp_path, archive)
    except BaseException:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise
    return PackResult(
        archive=archive,
        files=files,
        dirs=dirs,
        size_bytes=archive.stat().st_size,
        skipped=skipped,
    )


@dataclass(frozen=True)
class _ArchiveEntry:
    info: zipfile.ZipInfo
    rel_parts: tuple[str, ...]
    is_dir: bool


def _inspect_archive(zf: zipfile.ZipFile, source: str) -> tuple[str, list[_ArchiveEntry]]:
    """校验归档条目安全性，返回 (顶层目录名, 去掉顶层后的条目列表)。"""
    infos = zf.infolist()
    if not infos:
        raise MdResumeError(f"归档为空：{source}")
    top: str | None = None
    entries: list[_ArchiveEntry] = []
    file_count = 0
    total_size = 0
    for info in infos:
        if info.flag_bits & 0x1:
            raise MdResumeError(f"不支持加密的归档条目：{info.filename}")
        name = info.filename
        if "\\" in name:
            raise MdResumeError(f"归档包含非法路径（反斜杠）：{name!r}")
        is_dir = name.endswith("/")
        stripped = name.rstrip("/")
        if not stripped:
            continue
        pure = PurePosixPath(stripped)
        parts = pure.parts
        if pure.is_absolute() or not parts or any(part in ("", ".", "..") for part in parts):
            raise MdResumeError(f"归档包含不安全路径：{name!r}")
        if any(":" in part for part in parts):
            raise MdResumeError(f"归档包含不安全的路径字符：{name!r}")
        if top is None:
            top = parts[0]
        elif parts[0] != top:
            raise MdResumeError("不是 mdresume 工程归档：顶层应只有一个工程目录")
        mode = (info.external_attr >> 16) & 0o170000
        if mode == stat.S_IFLNK:
            raise MdResumeError(f"归档包含符号链接，已拒绝：{name!r}")
        if mode == stat.S_IFDIR:
            is_dir = True
        rel_parts = tuple(parts[1:])
        if not is_dir:
            if not rel_parts:
                raise MdResumeError(f"归档顶层目录名被一个文件占用：{name!r}")
            file_count += 1
            total_size += max(0, info.file_size)
            if file_count > MAX_ARCHIVE_FILES:
                raise MdResumeError(f"归档文件数量超过限制（{MAX_ARCHIVE_FILES}）")
            if total_size > MAX_ARCHIVE_BYTES:
                raise MdResumeError("归档解压后体积过大，已拒绝")
        entries.append(_ArchiveEntry(info=info, rel_parts=rel_parts, is_dir=is_dir))
    if top is None:
        raise MdResumeError(f"归档为空：{source}")
    # 拒绝文件与目录路径互相冲突的归档（例如既是文件又是另一个条目的父目录）
    file_paths = {entry.rel_parts for entry in entries if not entry.is_dir and entry.rel_parts}
    dir_paths = {entry.rel_parts for entry in entries if entry.is_dir and entry.rel_parts}
    for entry in entries:
        if not entry.rel_parts:
            continue
        if entry.is_dir:
            if entry.rel_parts in file_paths:
                raise MdResumeError(f"归档条目路径冲突：{entry.info.filename!r}")
            continue
        if entry.rel_parts in dir_paths:
            raise MdResumeError(f"归档条目路径冲突：{entry.info.filename!r}")
        for depth in range(1, len(entry.rel_parts)):
            if entry.rel_parts[:depth] in file_paths:
                raise MdResumeError(f"归档条目路径冲突：{entry.info.filename!r}")
    return top, entries


def _manifest_from_entries(zf: zipfile.ZipFile, entries: list[_ArchiveEntry], source: str) -> dict[str, Any]:
    for entry in entries:
        if not entry.is_dir and entry.rel_parts == (MANIFEST_NAME,):
            try:
                raw = zf.read(entry.info).decode("utf-8")
            except (UnicodeDecodeError, OSError, KeyError, zipfile.BadZipFile) as exc:
                raise MdResumeError(f"读取归档内的工程元数据失败：{source}：{exc}") from exc
            try:
                data = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise MdResumeError(f"归档内的 {MANIFEST_NAME} 不是合法 JSON：{source}：{exc}") from exc
            return validate_workspace_manifest(data, f"{source}:{MANIFEST_NAME}")
    raise MdResumeError(f"不是 mdresume 工程归档：缺少 {MANIFEST_NAME}（{source}）")


def _open_zip(path: str | os.PathLike[str]) -> tuple[Path, zipfile.ZipFile]:
    archive = Path(path).expanduser()
    if not archive.exists():
        raise MdResumeError(f"找不到归档文件：{archive}")
    if not archive.is_file():
        raise MdResumeError(f"归档路径不是文件：{archive}")
    try:
        return archive, zipfile.ZipFile(archive, "r")
    except zipfile.BadZipFile as exc:
        raise MdResumeError(f"不是有效的 zip 归档：{archive}") from exc
    except OSError as exc:
        raise MdResumeError(f"无法读取归档：{archive}：{exc}") from exc


def unpack_workspace(archive: str | os.PathLike[str], directory: str | os.PathLike[str] | None = None) -> Path:
    """读取工程归档并解压为一个工程目录，返回解压后的路径。"""
    archive_path, zf = _open_zip(archive)
    with zf:
        top, entries = _inspect_archive(zf, str(archive_path))
        _manifest_from_entries(zf, entries, str(archive_path))

        dest = Path(directory).expanduser() if directory is not None else Path.cwd() / top
        if dest.exists():
            raise MdResumeError(f"目标目录已存在：{dest}；请换一个目标目录，或先确认后手动移走旧目录")
        dest = dest.resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp_root = Path(tempfile.mkdtemp(prefix=".mdresume-unpack-", dir=str(dest.parent)))
        tmp_resolved = tmp_root.resolve()
        try:
            for entry in entries:
                if not entry.rel_parts:
                    continue
                target = tmp_root.joinpath(*entry.rel_parts)
                resolved = target.resolve()
                if resolved != tmp_resolved and tmp_resolved not in resolved.parents:
                    raise MdResumeError(f"归档条目试图写到目标目录之外：{entry.info.filename!r}")
                if entry.is_dir:
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(entry.info) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
            # 空目录条目可能缺失，补齐标准目录
            (tmp_root / "applications").mkdir(exist_ok=True)
            read_workspace_manifest(tmp_root, required=True)
            os.replace(tmp_root, dest)
        except BaseException:
            shutil.rmtree(tmp_root, ignore_errors=True)
            raise
    return dest


def inspect_archive(archive: str | os.PathLike[str]) -> dict[str, Any]:
    """只读取归档并返回摘要，不解压。"""
    archive_path, zf = _open_zip(archive)
    with zf:
        top, entries = _inspect_archive(zf, str(archive_path))
        manifest = _manifest_from_entries(zf, entries, str(archive_path))
        files = [entry.rel_parts for entry in entries if not entry.is_dir and entry.rel_parts]
        file_set = set(files)
        return {
            "archive": str(archive_path.resolve()),
            "top_dir": top,
            "manifest": manifest,
            "files": len(files),
            "size_bytes": archive_path.stat().st_size,
            "has_me": ("me.yaml",) in file_set,
            "has_projects": ("projects.yaml",) in file_set,
            "has_applications": any(parts and parts[0] == "applications" for parts in files),
        }


def collect_workspace_info(workspace: Workspace) -> dict[str, Any]:
    """汇总当前工程的信息（不要求完全通过校验）。"""
    meta = read_workspace_manifest(workspace.root, required=False)
    me, me_errors, _ = load_me(workspace, allow_missing=True)
    projects, project_errors, _ = load_projects(workspace, me, allow_missing=True)
    apps_dir = workspace.applications_dir
    app_count = sum(1 for child in apps_dir.iterdir() if child.is_dir()) if apps_dir.is_dir() else 0
    config = load_llm_config(required=False)
    return {
        "root": str(workspace.root),
        "name": workspace.display_name,
        "legacy": workspace.legacy,
        "manifest": meta,
        "experiences": len(me.get("experiences", [])),
        "projects": len(projects),
        "applications": app_count,
        "has_me": workspace.me_path.is_file(),
        "has_projects": workspace.projects_path.is_file(),
        "check_ok": not me_errors and not project_errors,
        "model": {
            "configured": config is not None,
            "base_url": config.base_url if config else "",
            "model": config.model if config else "",
        },
    }


def read_workspace_for_info(path: str | os.PathLike[str] | None = None) -> tuple[str, dict[str, Any]]:
    """供 `mdresume info [路径]` 使用：返回 ("archive" | "workspace", 信息字典)。"""
    if path is None:
        workspace = discover_workspace()
        return "workspace", collect_workspace_info(workspace)
    target = Path(path).expanduser()
    if not target.exists():
        raise MdResumeError(f"找不到路径：{target}")
    if target.is_file():
        return "archive", inspect_archive(target)
    workspace = discover_workspace(target)
    return "workspace", collect_workspace_info(workspace)
