"""HTML → PDF 的渲染后端：本机 Chrome / Chromium / Edge（首选）或 WeasyPrint（可选依赖）。"""

from __future__ import annotations

import html
import importlib.util
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .errors import MdResumeError

BACKENDS = ("auto", "chrome", "weasyprint")

ENV_BROWSERS = ("MDRESUME_BROWSER", "CHROME", "CHROME_PATH")

# 依次尝试的浏览器：PATH 中的可执行文件名 + macOS / Windows 常见安装位置
BROWSER_CANDIDATES = (
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
    "microsoft-edge",
    "microsoft-edge-stable",
    "brave-browser",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe",
    r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe",
)

NO_ENGINE_MSG = (
    "未找到可用的 PDF 渲染引擎。任选其一：\n"
    "  1. 安装 Google Chrome / Chromium / Microsoft Edge（会自动识别），或用 --browser 指定路径；\n"
    '  2. 安装 WeasyPrint：pip install "mdresume-pdf[weasy]"'
)


def find_browser(explicit: str | os.PathLike[str] | None = None) -> str | None:
    """查找可用的 Chrome / Chromium / Edge 可执行文件。

    explicit 优先；否则读取环境变量 MDRESUME_BROWSER / CHROME / CHROME_PATH，
    再依次检查 PATH 与常见安装路径。找不到时返回 None；显示指定却找不到则抛错。
    """
    if explicit is not None:
        candidates = [str(explicit)]
    else:
        candidates = []
        for var in ENV_BROWSERS:
            val = os.environ.get(var)
            if val:
                candidates.append(val)
        candidates.extend(BROWSER_CANDIDATES)

    for candidate in candidates:
        expanded = os.path.expanduser(os.path.expandvars(candidate))
        if os.path.isabs(expanded):
            if os.path.isfile(expanded):
                return expanded
        else:
            found = shutil.which(expanded)
            if found:
                return found

    if explicit is not None:
        raise MdResumeError(f"找不到指定的浏览器：{explicit}")
    return None


def _has_weasyprint() -> bool:
    try:
        return importlib.util.find_spec("weasyprint") is not None
    except (ImportError, ValueError):
        return False


def resolve_backend(backend: str = "auto", browser: str | os.PathLike[str] | None = None) -> tuple[str, str | None]:
    """决定实际使用的后端，返回 ("chrome", 浏览器路径) 或 ("weasyprint", None)。"""
    if backend not in BACKENDS:
        raise MdResumeError(f"不支持的后端：{backend}（可选 {' / '.join(BACKENDS)}）")

    if backend == "weasyprint":
        return "weasyprint", None

    if backend == "chrome":
        found = find_browser(browser)
        if not found:
            raise MdResumeError(NO_ENGINE_MSG)
        return "chrome", found

    # auto：优先本机浏览器（排版最接近浏览器所见），其次 WeasyPrint
    found = find_browser(browser)
    if found:
        return "chrome", found
    if _has_weasyprint():
        return "weasyprint", None
    raise MdResumeError(NO_ENGINE_MSG)


def _export_with_browser(html_path: Path, pdf_path: Path, browser: str) -> None:
    """用无头浏览器把 HTML 打印为 PDF（A4 与边距由页面 @page 决定）。"""
    uri = html_path.resolve().as_uri()
    target = pdf_path.resolve()
    last_error = ""

    # 新版 Chromium 用 --headless=new；旧版不识别时退回 --headless
    for headless in ("--headless=new", "--headless"):
        if target.exists():
            target.unlink()
        with tempfile.TemporaryDirectory(prefix="mdresume-profile-") as profile:
            cmd = [
                browser,
                headless,
                "--no-sandbox",
                "--disable-gpu",
                "--disable-extensions",
                "--disable-background-networking",
                "--no-pdf-header-footer",
                f"--user-data-dir={profile}",
                f"--print-to-pdf={target}",
                uri,
            ]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
            except subprocess.TimeoutExpired:
                last_error = "浏览器打印超时（90 秒）"
                continue
            except OSError as exc:
                raise MdResumeError(f"无法启动浏览器 {browser}：{exc}") from exc

        if target.exists() and target.stat().st_size > 0:
            return
        lines = [ln for ln in (proc.stderr or "").splitlines() if ln.strip()]
        last_error = lines[-1] if lines else f"退出码 {proc.returncode}"
        # 参数本身没问题（例如页面加载出错）就不必再换参数重试
        if proc.returncode == 0 or "headless" not in last_error.lower():
            break

    raise MdResumeError(f"浏览器导出 PDF 失败：{last_error}")


def _export_with_weasyprint(html_text: str, pdf_path: Path, base_url: str | None) -> None:
    try:
        from weasyprint import HTML
    except Exception as exc:  # ImportError，或缺少 pango 等系统库
        raise MdResumeError(
            '未安装 WeasyPrint 或缺少其系统依赖，请执行 pip install "mdresume-pdf[weasy]"，'
            "系统依赖见 https://doc.courtbouillon.org/weasyprint/stable/first_steps.html"
        ) from exc

    try:
        HTML(string=html_text, base_url=base_url).write_pdf(str(pdf_path))
    except Exception as exc:
        raise MdResumeError(f"WeasyPrint 渲染失败：{exc}") from exc


def export_pdf(
    html_text: str,
    pdf_path: str | os.PathLike[str],
    *,
    base_url: str | None = None,
    backend: str = "auto",
    browser: str | os.PathLike[str] | None = None,
) -> Path:
    """把完整 HTML 文本渲染为 PDF 文件，返回 PDF 路径。

    backend: "auto"（默认）| "chrome" | "weasyprint"
    base_url: HTML 中相对资源（图片、字体等）的基准目录，形如 file:///path/ 或本地目录路径
    """
    target = Path(pdf_path).expanduser()
    if target.suffix.lower() != ".pdf":
        target = target.with_suffix(".pdf")
    target.parent.mkdir(parents=True, exist_ok=True)

    chosen, browser_path = resolve_backend(backend, browser)
    base = None
    if base_url:
        base = base_url if "://" in base_url else Path(base_url).resolve().as_uri() + "/"

    if chosen == "weasyprint":
        _export_with_weasyprint(html_text, target, base)
        return target

    # Chrome / Chromium / Edge：需要一个本地 HTML 文件
    doc = html_text
    if base:
        doc = doc.replace("<head>", f'<head>\n<base href="{html.escape(base, quote=True)}">', 1)
    with tempfile.TemporaryDirectory(prefix="mdresume-html-") as tmp:
        tmp_html = Path(tmp) / "resume.html"
        tmp_html.write_text(doc, encoding="utf-8")
        _export_with_browser(tmp_html, target, browser_path or "")
    return target
