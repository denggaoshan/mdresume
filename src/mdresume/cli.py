"""mdresume 命令行入口。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .api import generate
from .errors import MdResumeError
from .template import STARTER_MD
from .theme import THEMES

EPILOG = """示例：
  mdresume resume.md                     在同目录生成 resume.pdf
  mdresume resume.md -o out/cv.pdf       指定输出文件
  mdresume resume.md -o out/ --html      输出到目录，并保留 out/cv.html
  mdresume resume.md --theme mono        使用黑白朴素风格
  mdresume resume.md --css my.css        追加自定义样式
  mdresume init my-resume.md             生成一份可编辑的模板
"""


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="mdresume",
        description="把 Markdown 简历一键渲染成 A4 PDF（优先用本机 Chrome/Chromium/Edge，其次 WeasyPrint）。",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("input", nargs="?", help="输入 Markdown 文件（.md / .markdown）")
    p.add_argument("-o", "--output", metavar="PDF", help="输出 PDF 路径或目录；默认与输入同目录同名")
    p.add_argument("--html", nargs="?", const="", metavar="PATH", help="同时保留 HTML；不写 PATH 则与 PDF 同目录同名")
    p.add_argument("--css", metavar="FILE", help="追加自定义 CSS 文件（覆盖默认主题）")
    p.add_argument(
        "--theme",
        choices=THEMES,
        default="default",
        help="内置风格（默认 default：经典蓝；mono：黑白朴素；serif：学术衬线；compact：紧凑单页）",
    )
    p.add_argument(
        "--backend",
        choices=("auto", "chrome", "weasyprint"),
        default="auto",
        help="PDF 渲染后端（默认 auto：优先本机浏览器，其次 WeasyPrint）",
    )
    p.add_argument("--browser", metavar="PATH", help="指定 Chrome / Chromium / Edge 可执行文件路径")
    p.add_argument("-V", "--version", action="version", version=f"%(prog)s {__version__}")
    return p


def _cmd_init(argv: list[str]) -> int:
    p = argparse.ArgumentParser(
        prog="mdresume init",
        description="生成一份示例简历模板（Markdown），编辑后运行 mdresume <文件> 即可得到 PDF。",
    )
    p.add_argument("path", nargs="?", default="resume.md", help="输出路径（默认 ./resume.md）")
    p.add_argument("-f", "--force", action="store_true", help="覆盖已存在的文件")
    args = p.parse_args(argv)

    dst = Path(args.path).expanduser()
    if dst.suffix.lower() not in (".md", ".markdown"):
        dst = dst / "resume.md"
    if dst.exists() and not args.force:
        print(f"{dst} 已存在；如需覆盖请加 --force", file=sys.stderr)
        return 1
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(STARTER_MD, encoding="utf-8")
    except OSError as exc:
        print(f"错误：写入 {dst} 失败：{exc}", file=sys.stderr)
        return 1
    print(f"已生成模板：{dst}")
    print(f"下一步：编辑内容后运行  mdresume {dst}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)

    if args_list and args_list[0] == "init":
        return _cmd_init(args_list[1:])

    parser = build_parser()
    args = parser.parse_args(args_list)
    if not args.input:
        parser.print_help()
        return 2

    try:
        pdf_path = generate(
            args.input,
            args.output,
            html_path=args.html,
            css=args.css,
            theme=args.theme,
            backend=args.backend,
            browser=args.browser,
        )
    except MdResumeError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1

    print(f"已生成 PDF：{pdf_path}")
    if args.html is not None:
        html_out = Path(args.html).expanduser() if args.html else pdf_path.with_suffix(".html")
        if html_out.exists() and html_out.is_dir():
            html_out = html_out / (pdf_path.stem + ".html")
        print(f"已保留 HTML：{html_out}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
