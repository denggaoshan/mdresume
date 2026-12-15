"""Markdown（简历常用子集）→ A4 打印版 HTML。

支持的语法：
  # / ## / ### 标题、段落、无序 / 有序列表、**加粗**、[链接](url)、`行内代码`、--- 分隔线。
  # 姓名 之后、第一条 --- 之前的内容渲染为居中头部（副标题 + 联系方式）。
  ### 标题 中用全角「｜」分隔且最后一段形如 2023.07 – 至今 / 2023 时，自动右对齐日期。
"""

from __future__ import annotations

import html
import re

from .errors import MdResumeError
from .theme import DEFAULT_CSS, HTML_TEMPLATE, THEME_CSS, THEMES

DATE_RE = re.compile(r"^(?:\d{4}(?:\.\d{1,2})?)(?:\s*[–—~-]\s*(?:\d{4}(?:\.\d{1,2})?|至今|现在|今|present|now))?$", re.I)


def inline(text: str) -> str:
    """转义 HTML 并渲染行内语法。"""
    text = html.escape(text, quote=False)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    return text


def render_h3(text: str) -> str:
    parts = [p.strip() for p in text.split("｜")]
    if len(parts) >= 3 and DATE_RE.match(parts[-1]):
        left = '<span class="sep">｜</span>'.join(inline(p) for p in parts[:-1])
        return (
            '<h3 class="entry">'
            f'<span class="entry-main">{left}</span>'
            f'<span class="entry-date">{inline(parts[-1])}</span>'
            "</h3>"
        )
    return f"<h3>{inline(text)}</h3>"


def parse(md: str) -> tuple[str, str]:
    """把 Markdown 文本解析为 (标题, 正文 HTML 片段)。"""
    lines = md.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    n = len(lines)
    i = 0
    title = "简历"
    out: list[str] = []

    while i < n and not lines[i].strip():
        i += 1

    # 头部：姓名 + 副标题 + 联系方式，直到第一条分隔线或下一个二级标题
    if i < n and lines[i].startswith("# "):
        title = lines[i][2:].strip() or title
        i += 1
        paras: list[str] = []
        buf: list[str] = []
        while i < n:
            s = lines[i].strip()
            if s == "---" or s.startswith("## "):
                break
            if s:
                buf.append(s)
            elif buf:
                paras.append(" ".join(buf))
                buf = []
            i += 1
        if buf:
            paras.append(" ".join(buf))
        body = "".join(f"<p>{inline(p)}</p>" for p in paras)
        out.append(f"<header><h1>{inline(title)}</h1>{body}</header>")
        if i < n and lines[i].strip() == "---":
            i += 1

    list_tag: str | None = None
    para: list[str] = []

    def flush_para() -> None:
        nonlocal para
        if para:
            out.append(f"<p>{inline(' '.join(para))}</p>")
            para = []

    def close_list() -> None:
        nonlocal list_tag
        if list_tag:
            out.append(f"</{list_tag}>")
            list_tag = None

    while i < n:
        s = lines[i].strip()
        i += 1

        if not s:
            flush_para()
            close_list()
            continue

        if s == "---":
            flush_para()
            close_list()
            out.append("<hr>")
            continue

        if s.startswith("### "):
            flush_para()
            close_list()
            out.append(render_h3(s[4:].strip()))
            continue

        if s.startswith("## "):
            flush_para()
            close_list()
            out.append(f"<h2>{inline(s[3:].strip())}</h2>")
            continue

        if s.startswith("# "):
            flush_para()
            close_list()
            out.append(f"<h1>{inline(s[2:].strip())}</h1>")
            continue

        m = re.match(r"^[-*] +(.+)$", s)
        if m:
            flush_para()
            if list_tag != "ul":
                close_list()
                out.append("<ul>")
                list_tag = "ul"
            out.append(f"<li>{inline(m.group(1))}</li>")
            continue

        m = re.match(r"^\d+[.)] +(.+)$", s)
        if m:
            flush_para()
            if list_tag != "ol":
                close_list()
                out.append("<ol>")
                list_tag = "ol"
            out.append(f"<li>{inline(m.group(1))}</li>")
            continue

        # 普通段落（列表项后的续行按新段落处理）
        close_list()
        para.append(s)

    flush_para()
    close_list()
    return title, "\n".join(out)


def render_html(markdown_text: str, extra_css: str = "", theme: str = "default") -> str:
    """把 Markdown 简历文本渲染为完整的 HTML 文档。

    theme 选择内置风格（default / mono / serif / compact）；
    extra_css 会追加在主题之后，可用于覆盖颜色、字号、页边距等样式。
    """
    if theme not in THEME_CSS:
        raise MdResumeError(f"不支持的主题：{theme}（可选 {' / '.join(THEMES)}）")
    title, body = parse(markdown_text)
    parts = [DEFAULT_CSS]
    if THEME_CSS[theme]:
        parts.append(f"/* ---- 主题：{theme} ---- */\n{THEME_CSS[theme]}")
    if extra_css.strip():
        parts.append("/* ---- 自定义样式 ---- */\n" + extra_css.strip())
    css = "\n\n".join(parts)
    return (
        HTML_TEMPLATE.replace("{{title}}", html.escape(title))
        .replace("{{css}}", css)
        .replace("{{body}}", body)
    )
