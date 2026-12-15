"""高层 API：把 Markdown 文件一键生成 PDF。"""

from __future__ import annotations

import os
from pathlib import Path

from .errors import MdResumeError
from .pdf import export_pdf
from .render import render_html


def _resolve_pdf_output(src: Path, output_pdf: str | os.PathLike[str] | None) -> Path:
    """-o 可以是 .pdf 文件路径，也可以是目录（含不存在、不带后缀或带结尾斜杠的写法）。"""
    if output_pdf is None:
        return src.with_suffix(".pdf")
    raw = str(output_pdf)
    out = Path(raw).expanduser()
    if out.exists() and out.is_dir():
        return out / (src.stem + ".pdf")
    if raw.endswith(("/", os.sep)) or out.suffix.lower() != ".pdf":
        return out / (src.stem + ".pdf")
    return out


def generate(
    input_md: str | os.PathLike[str],
    output_pdf: str | os.PathLike[str] | None = None,
    *,
    html_path: str | os.PathLike[str] | None = None,
    css: str | os.PathLike[str] | None = None,
    theme: str = "default",
    backend: str = "auto",
    browser: str | os.PathLike[str] | None = None,
) -> Path:
    """把 Markdown 简历生成 PDF，返回生成的 PDF 路径。

    input_md    输入文件（.md / .markdown，UTF-8）
    output_pdf  输出 .pdf 路径或目录；默认与输入同目录同名
    html_path   若提供，同时保留 HTML；传空字符串 "" 表示与 PDF 同目录同名
    css         额外 CSS 文件路径（追加在主题之后，用于覆盖样式）
    theme       内置主题：default / mono / serif / compact
    backend     "auto"（默认：优先本机 Chrome/Chromium/Edge，其次 WeasyPrint）、"chrome"、"weasyprint"
    browser     指定浏览器可执行文件；默认自动查找，也读取环境变量 MDRESUME_BROWSER / CHROME
    """
    src = Path(input_md).expanduser()
    if not src.exists():
        raise MdResumeError(f"找不到输入文件：{src}")
    if not src.is_file():
        raise MdResumeError(f"输入路径不是文件：{src}")
    if src.suffix.lower() not in (".md", ".markdown"):
        raise MdResumeError(f"输入文件应为 .md / .markdown：{src}")

    extra_css = ""
    if css is not None:
        css_path = Path(css).expanduser()
        if not css_path.is_file():
            raise MdResumeError(f"找不到 CSS 文件：{css_path}")
        extra_css = css_path.read_text(encoding="utf-8")

    try:
        markdown_text = src.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise MdResumeError(f"无法以 UTF-8 读取 {src}，请将文件另存为 UTF-8 编码") from exc
    except OSError as exc:
        raise MdResumeError(f"读取 {src} 失败：{exc}") from exc

    pdf_path = _resolve_pdf_output(src, output_pdf)
    html_text = render_html(markdown_text, extra_css=extra_css, theme=theme)

    if html_path is not None:
        keep = Path(html_path).expanduser() if str(html_path) else pdf_path.with_suffix(".html")
        if keep.exists() and keep.is_dir():
            keep = keep / (pdf_path.stem + ".html")
        keep.parent.mkdir(parents=True, exist_ok=True)
        keep.write_text(html_text, encoding="utf-8")

    export_pdf(
        html_text,
        pdf_path,
        base_url=str(src.resolve().parent),
        backend=backend,
        browser=browser,
    )
    return pdf_path
