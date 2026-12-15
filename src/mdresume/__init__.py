"""mdresume — 把 Markdown 简历一键渲染成 A4 PDF。

命令行：
    mdresume resume.md -o resume.pdf

作为库使用：
    from mdresume import generate, render_html

    generate("resume.md", "resume.pdf")
    html = render_html("# 张三\\n\\n**后端工程师**")
"""

from .api import generate
from .errors import MdResumeError
from .pdf import export_pdf, find_browser
from .render import render_html
from .template import STARTER_MD

__version__ = "0.1.0"
__all__ = [
    "generate",
    "render_html",
    "export_pdf",
    "find_browser",
    "MdResumeError",
    "STARTER_MD",
    "__version__",
]
