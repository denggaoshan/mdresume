"""mdresume 单元测试（仅依赖标准库，可用 python -m unittest discover -s tests 运行）。"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import mdresume
from mdresume import MdResumeError, generate, render_html
from mdresume.api import _resolve_pdf_output
from mdresume.cli import main
from mdresume.pdf import resolve_backend

SAMPLE = """# 测试用户

**后端工程师 · 3 年经验**

上海 · test@example.com · [主页](https://example.com)

---

## 工作经历

### 甲公司｜高级工程师｜2023.07 – 至今

负责核心服务。

- 做了 **A** 和 `B`，结果提升 30%。
- 详见 [项目](https://example.com/a?x=1&y=2)。

## 技能

1. Go
2. Python
"""


def engine_available() -> bool:
    try:
        resolve_backend("auto")
        return True
    except MdResumeError:
        return False


class RenderTests(unittest.TestCase):
    def test_header_contains_name_and_contacts(self):
        html = render_html(SAMPLE)
        self.assertIn("<header><h1>测试用户</h1>", html)
        self.assertIn("<strong>后端工程师 · 3 年经验</strong>", html)
        self.assertIn('<a href="https://example.com">主页</a>', html)
        self.assertIn("<!DOCTYPE html>", html)

    def test_entry_date_is_right_aligned(self):
        html = render_html(SAMPLE)
        self.assertIn('<h3 class="entry">', html)
        self.assertIn('<span class="entry-date">2023.07 – 至今</span>', html)
        self.assertIn('甲公司<span class="sep">｜</span>高级工程师', html)

    def test_plain_h3_without_date(self):
        html = render_html("## 模块\n\n### 只是小标题\n")
        self.assertIn("<h3>只是小标题</h3>", html)
        self.assertNotIn('<h3 class="entry">', html)

    def test_inline_and_lists(self):
        html = render_html(SAMPLE)
        self.assertIn("<strong>A</strong>", html)
        self.assertIn("<code>B</code>", html)
        self.assertIn('<a href="https://example.com/a?x=1&amp;y=2">项目</a>', html)
        self.assertIn("<ul>\n<li>", html)
        self.assertIn("<ol>\n<li>Go</li>", html)
        self.assertIn("<h2>技能</h2>", html)

    def test_html_is_escaped(self):
        html = render_html("# <script>alert(1)</script>\n\n正文 <b>x</b>\n")
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertIn("正文 &lt;b&gt;x&lt;/b&gt;", html)

    def test_extra_css_is_appended_after_default(self):
        html = render_html(SAMPLE, extra_css=":root { --accent: #b00020; }")
        self.assertIn("/* ---- 自定义样式 ---- */", html)
        self.assertLess(html.index("--accent: #1f4e79"), html.index("--accent: #b00020"))

    def test_title_falls_back_without_h1(self):
        self.assertIn("<title>简历</title>", render_html("## 技能\n\n- Go\n"))

    def test_invalid_date_like_tail_stays_plain(self):
        html = render_html("### 公司｜职位｜不是日期\n")
        self.assertIn("<h3>公司｜职位｜不是日期</h3>", html)


class ThemeTests(unittest.TestCase):
    def test_builtin_themes_available(self):
        self.assertEqual(mdresume.THEMES, ("default", "mono", "serif", "compact"))

    def test_default_has_no_theme_override(self):
        html = render_html(SAMPLE)
        self.assertNotIn("主题：", html)
        self.assertIn("--accent: #1f4e79", html)

    def test_mono_is_black_and_white(self):
        html = render_html(SAMPLE, theme="mono")
        self.assertIn("主题：mono", html)
        self.assertIn("--accent: #111111", html)
        self.assertIn("border-left: 0", html)
        self.assertLess(html.index("--accent: #1f4e79"), html.index("--accent: #111111"))

    def test_serif_and_compact_themes(self):
        serif = render_html(SAMPLE, theme="serif")
        self.assertIn("主题：serif", serif)
        self.assertIn("Georgia", serif)
        compact = render_html(SAMPLE, theme="compact")
        self.assertIn("主题：compact", compact)
        self.assertIn("--fs: 9.2pt", compact)

    def test_extra_css_is_appended_after_theme(self):
        html = render_html(SAMPLE, theme="mono", extra_css=":root { --accent: #b00020; }")
        self.assertLess(html.index("主题：mono"), html.index("自定义样式"))
        self.assertLess(html.index("--accent: #111111"), html.index("--accent: #b00020"))

    def test_invalid_theme_raises(self):
        with self.assertRaises(MdResumeError):
            render_html(SAMPLE, theme="nope")


class OutputPathTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.src = self.dir / "resume.md"
        self.src.write_text(SAMPLE, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_default_is_next_to_input(self):
        self.assertEqual(_resolve_pdf_output(self.src, None), self.dir / "resume.pdf")

    def test_explicit_pdf_file(self):
        self.assertEqual(_resolve_pdf_output(self.src, self.dir / "out" / "cv.pdf"), self.dir / "out" / "cv.pdf")

    def test_directory_forms(self):
        existing = self.dir / "out"
        existing.mkdir()
        self.assertEqual(_resolve_pdf_output(self.src, existing), existing / "resume.pdf")
        self.assertEqual(_resolve_pdf_output(self.src, self.dir / "newdir"), self.dir / "newdir" / "resume.pdf")
        self.assertEqual(_resolve_pdf_output(self.src, str(self.dir / "x") + os.sep), self.dir / "x" / "resume.pdf")


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self._cwd = os.getcwd()
        os.chdir(self.dir)

    def tearDown(self):
        os.chdir(self._cwd)
        self.tmp.cleanup()

    def test_init_creates_template_and_refuses_overwrite(self):
        self.assertEqual(main(["init"]), 0)
        dst = self.dir / "resume.md"
        self.assertTrue(dst.is_file())
        self.assertIn("# 张三", dst.read_text(encoding="utf-8"))
        self.assertEqual(main(["init"]), 1)
        dst.write_text("自定义", encoding="utf-8")
        self.assertEqual(main(["init", "--force"]), 0)
        self.assertIn("# 张三", dst.read_text(encoding="utf-8"))

    def test_init_accepts_directory_or_custom_name(self):
        self.assertEqual(main(["init", "docs"]), 0)
        self.assertTrue((self.dir / "docs" / "resume.md").is_file())
        self.assertEqual(main(["init", "cv.md"]), 0)
        self.assertTrue((self.dir / "cv.md").is_file())

    def test_missing_input_returns_1(self):
        self.assertEqual(main(["不存在.md"]), 1)

    def test_wrong_suffix_returns_1(self):
        (self.dir / "resume.txt").write_text("x", encoding="utf-8")
        self.assertEqual(main(["resume.txt"]), 1)

    def test_no_args_prints_help_and_returns_2(self):
        self.assertEqual(main([]), 2)

    def test_theme_flag_accepted_by_cli(self):
        self.assertEqual(main(["不存在.md", "--theme", "mono"]), 1)


@unittest.skipUnless(engine_available(), "没有可用的 PDF 渲染引擎（Chrome/Chromium/Edge 或 WeasyPrint）")
class GenerateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.src = self.dir / "resume.md"
        self.src.write_text(SAMPLE, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def assert_valid_pdf(self, path: Path):
        self.assertTrue(path.is_file(), f"PDF 不存在：{path}")
        data = path.read_bytes()
        self.assertTrue(data.startswith(b"%PDF"), "输出不是 PDF 文件")
        self.assertGreater(len(data), 2000)

    def test_generate_returns_pdf_path(self):
        pdf = generate(self.src)
        self.assertEqual(pdf, self.dir / "resume.pdf")
        self.assert_valid_pdf(pdf)

    def test_generate_with_output_dir_and_html(self):
        pdf = generate(self.src, self.dir / "out", html_path="")
        self.assertEqual(pdf, self.dir / "out" / "resume.pdf")
        self.assert_valid_pdf(pdf)
        html = (self.dir / "out" / "resume.html").read_text(encoding="utf-8")
        self.assertIn("<h1>测试用户</h1>", html)

    def test_generate_with_custom_html_path_and_css(self):
        css = self.dir / "theme.css"
        css.write_text(":root { --accent: #b00020; }", encoding="utf-8")
        html_path = self.dir / "debug" / "page.html"
        pdf = generate(self.src, self.dir / "cv.pdf", html_path=html_path, css=css)
        self.assert_valid_pdf(pdf)
        html = html_path.read_text(encoding="utf-8")
        self.assertIn("#b00020", html)

    def test_missing_css_raises(self):
        with self.assertRaises(MdResumeError):
            generate(self.src, css=self.dir / "nope.css")

    def test_generate_with_theme(self):
        html_path = self.dir / "mono.html"
        pdf = generate(self.src, self.dir / "mono.pdf", html_path=html_path, theme="mono")
        self.assert_valid_pdf(pdf)
        self.assertIn("主题：mono", html_path.read_text(encoding="utf-8"))

    def test_python_m_resume_module(self):
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
        proc = subprocess.run(
            [sys.executable, "-m", "mdresume", str(self.src), "-o", str(self.dir / "m.pdf"), "--html"],
            capture_output=True,
            text=True,
            env=env,
            timeout=120,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("已生成 PDF", proc.stdout)
        self.assert_valid_pdf(self.dir / "m.pdf")
        self.assertTrue((self.dir / "m.html").is_file())

    def test_package_metadata(self):
        self.assertEqual(mdresume.__version__, "0.2.0")
        self.assertIn("generate", mdresume.__all__)
        self.assertIn("THEMES", mdresume.__all__)


if __name__ == "__main__":
    unittest.main()
