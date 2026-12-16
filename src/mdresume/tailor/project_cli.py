"""工程生命周期命令：startworkspace / pack / unpack / info。"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from .project import (
    WORKSPACE_FORMAT_VERSION,
    create_workspace,
    pack_workspace,
    read_workspace_for_info,
    unpack_workspace,
)
from .storage import discover_workspace, read_workspace_manifest


def _parse(parser: argparse.ArgumentParser, argv: list[str]) -> tuple[argparse.Namespace | None, int]:
    try:
        return parser.parse_args(argv), 0
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return None, 0
        return None, int(code) if isinstance(code, int) else 1


def _format_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


def cmd_startworkspace(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="mdresume startworkspace",
        description="创建一个新工程（一个人的简历信息 = 一个工程目录），然后进入工程目录操作。",
    )
    parser.add_argument("name", help="工程名，例如 my-resume")
    parser.add_argument("directory", nargs="?", help="工程目录（默认使用工程名）")
    args, code = _parse(parser, argv)
    if args is None:
        return code
    workspace = create_workspace(args.name, args.directory)
    try:
        shown = str(workspace.root.relative_to(Path.cwd().resolve()))
    except ValueError:
        shown = str(workspace.root)
    print(f"已创建工程：{workspace.display_name}")
    print(f"目录：{shown}")
    print("工程结构：")
    print(f"  {shown}/")
    print("  ├── mdresume.json    # 工程元数据与格式版本")
    print("  ├── me.yaml          # 基本信息、教育、经历、技能、荣誉")
    print("  ├── projects.yaml    # 项目库（当前为空）")
    print("  ├── applications/    # tailor 输出目录")
    print("  └── .gitignore")
    print("")
    print("下一步：")
    print(f"  cd {shown}")
    print("  mdresume import resume.pdf   # 可选：从已有简历 PDF 提取资料")
    print("  mdresume edit me             # 或手动填写个人资料")
    print("  mdresume add                 # 添加项目卡")
    print("  mdresume check")
    print("  mdresume tailor jd.txt --pages 2")
    return 0


def cmd_pack(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="mdresume pack",
        description="把当前工程整体打包成 zip，便于备份、迁移或在另一台机器读取。",
    )
    parser.add_argument(
        "output",
        nargs="?",
        help="输出 .zip 路径或目录；默认放到工程父目录：<工程目录名>-mdresume-<日期>.zip",
    )
    args, code = _parse(parser, argv)
    if args is None:
        return code
    workspace = discover_workspace()
    result = pack_workspace(workspace, args.output)
    print(f"已打包工程：{workspace.display_name}")
    print(f"归档文件：{result.archive}")
    print(f"包含：{result.files} 个文件，{result.dirs} 个目录，共 {_format_size(result.size_bytes)}")
    for rel in result.skipped:
        print(f"[提示] 已跳过符号链接：{rel}")
    print("")
    print("在另一台机器或另一个目录读取：")
    print(f"  mdresume unpack {result.archive}")
    print(f"  mdresume info {result.archive}")
    return 0


def cmd_unpack(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="mdresume unpack",
        description="读取 mdresume pack 生成的工程归档，并解压成一个可继续使用的工程目录。",
    )
    parser.add_argument("archive", help="工程归档 .zip 路径")
    parser.add_argument("directory", nargs="?", help="解压到的目标目录（默认在当前目录创建归档里的顶层目录）")
    args, code = _parse(parser, argv)
    if args is None:
        return code
    dest = unpack_workspace(args.archive, args.directory)
    manifest = read_workspace_manifest(dest) or {}
    print(f"已读取工程：{manifest.get('name', dest.name)}")
    print(f"解压目录：{dest}")
    print("")
    print("下一步：")
    print(f"  cd {dest}")
    print("  mdresume info")
    print("  mdresume check")
    return 0


def _print_archive_info(path: Any, data: dict[str, Any]) -> None:
    manifest = data["manifest"]
    print(f"归档：{path}")
    print(f"工程：{manifest['name']}（工程格式 v{manifest.get('version', WORKSPACE_FORMAT_VERSION)}）")
    print(f"顶层目录：{data['top_dir']}")
    if manifest.get("created_at"):
        print(f"创建时间：{manifest['created_at']}")
    if manifest.get("mdresume_version"):
        print(f"创建工具版本：mdresume {manifest['mdresume_version']}")
    print(f"文件数量：{data['files']}（{_format_size(data['size_bytes'])}）")
    includes = []
    if data.get("has_me"):
        includes.append("me.yaml")
    if data.get("has_projects"):
        includes.append("projects.yaml")
    if data.get("has_applications"):
        includes.append("applications/")
    print("包含：" + ("、".join(includes) if includes else "—"))
    print(f"读取工程：mdresume unpack {path}")


def _print_workspace_info(data: dict[str, Any]) -> None:
    manifest = data.get("manifest")
    print(f"工程：{data['name']}")
    print(f"目录：{data['root']}")
    if manifest:
        print(f"类型：mdresume 工程（格式 v{manifest.get('version', WORKSPACE_FORMAT_VERSION)}）")
        if manifest.get("created_at"):
            print(f"创建时间：{manifest['created_at']}")
    else:
        print("类型：旧版工作目录（无 mdresume.json，仍可直接使用；pack 时会在归档里补全元数据）")
    print(f"校验状态：{'通过' if data.get('check_ok') else '存在问题（运行 mdresume check 查看）'}")
    print(f"工作经历：{data['experiences']} 段")
    print(f"项目库：{data['projects']} 张项目卡")
    print(f"生成记录：{data['applications']} 个（applications/）")
    model = data.get("model", {})
    if model.get("configured"):
        print(f"模型配置：已配置（{model.get('base_url', '')} · {model.get('model', '')}）")
    else:
        print("模型配置：未配置（运行 mdresume connect）")


def cmd_info(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="mdresume info",
        description="查看当前工程，或读取一个工程目录 / 工程归档 .zip 的摘要信息。",
    )
    parser.add_argument("path", nargs="?", help="工程目录或归档 .zip；不传则查看当前工程")
    args, code = _parse(parser, argv)
    if args is None:
        return code
    mode, data = read_workspace_for_info(args.path)
    if mode == "archive":
        _print_archive_info(args.path, data)
    else:
        _print_workspace_info(data)
    return 0
