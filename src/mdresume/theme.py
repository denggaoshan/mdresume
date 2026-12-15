"""默认主题、内置风格（default / mono / serif / compact）与 HTML 文档骨架。

样式同时兼容 Chromium 与 WeasyPrint：标题分隔线用 border-left，
日期右对齐用 table-cell 布局，避免依赖 flex gap 等较新的特性。
"""

DEFAULT_CSS = """
@page { size: A4; margin: 13mm 15mm; }
:root {
  --accent: #1f4e79;
  --ink: #1b1f24;
  --muted: #5b6673;
  --line: #d7dde5;
  --fs: 10pt;
  --page-bg: #eef1f5;
  --sep: #9aa7b5;
  --strong: #0f1419;
  --code-bg: #f1f4f8;
  --link-line: #8a99aa;
}
* { box-sizing: border-box; }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body {
  margin: 0;
  background: var(--page-bg);
  color: var(--ink);
  font-family: "Noto Sans CJK SC", "Source Han Sans SC", "PingFang SC", "Hiragino Sans GB",
    "Microsoft YaHei", -apple-system, "Segoe UI", Arial, sans-serif;
  font-size: var(--fs);
  line-height: 1.55;
  text-rendering: optimizeLegibility;
}
.page {
  width: 210mm;
  min-height: 297mm;
  margin: 28px auto;
  padding: 13mm 15mm;
  background: #fff;
  box-shadow: 0 6px 24px rgba(20, 35, 55, .14);
}
header {
  text-align: center;
  padding-bottom: 8px;
  border-bottom: 1.6px solid var(--accent);
}
h1 {
  margin: 0 0 2px;
  font-size: 22pt;
  font-weight: 700;
  letter-spacing: .14em;
  text-indent: .14em;
  line-height: 1.25;
}
header p { margin: 0; }
header p:first-of-type {
  margin-top: 2px;
  font-size: 11pt;
  font-weight: 600;
  color: var(--accent);
  letter-spacing: .06em;
}
header p:last-of-type {
  margin-top: 4px;
  font-size: 9.2pt;
  color: var(--muted);
}
a { color: inherit; text-decoration: none; border-bottom: 1px dotted var(--link-line); }
header a { color: var(--accent); border-bottom-color: currentColor; }
h2 {
  margin: 11px 0 4px;
  padding: 0 0 3px 8px;
  border-left: 4px solid var(--accent);
  border-bottom: 1px solid var(--line);
  font-size: 12pt;
  font-weight: 700;
  line-height: 1.4;
  letter-spacing: .08em;
  color: var(--accent);
}
h3 { margin: 7px 0 2px; font-size: 1.02em; font-weight: 700; color: var(--ink); }
h3.entry { display: table; width: 100%; }
h3.entry .entry-main { display: table-cell; vertical-align: baseline; }
h3.entry .sep { color: var(--sep); font-weight: 400; padding: 0 5px; }
h3.entry .entry-date {
  display: table-cell;
  vertical-align: baseline;
  text-align: right;
  padding-left: 14px;
  white-space: nowrap;
  font-size: .9em;
  font-weight: 500;
  color: var(--muted);
}
p { margin: 2px 0; }
strong { font-weight: 700; color: var(--strong); }
ul, ol { margin: 2px 0 4px; padding-left: 1.35em; }
li { margin: 2px 0; padding-left: 1px; }
li::marker { color: var(--accent); }
ul { list-style: disc; }
code {
  font-family: "JetBrains Mono", "SFMono-Regular", Consolas, monospace;
  font-size: .92em;
  background: var(--code-bg);
  padding: 0 3px;
  border-radius: 2px;
}
hr { border: 0; border-top: 1px solid var(--line); margin: 8px 0; }
h2 + h3, h2 + p, h2 + ul { margin-top: 4px; }
h3 + ul, h3 + ol { margin-top: 2px; }
li:last-child { margin-bottom: 4px; }
@media print {
  body { background: #fff; }
  .page { width: auto; min-height: 0; margin: 0; padding: 0; box-shadow: none; }
  li, h3 { break-inside: avoid; }
}
@media screen and (max-width: 820px) {
  .page { width: 100%; min-height: 0; margin: 0; padding: 24px 20px; box-shadow: none; }
  h3.entry, h3.entry .entry-main, h3.entry .entry-date { display: block; text-align: left; padding-left: 0; }
}
""".strip()

# 内置主题：在默认主题之后追加，只覆盖变量与少量结构性样式
THEME_CSS = {
    "default": "",
    "mono": """
/* 黑白朴素：纯黑白灰、无彩色强调 */
:root {
  --accent: #111111;
  --ink: #111111;
  --muted: #444444;
  --line: #b5b5b5;
  --fs: 10pt;
  --page-bg: #f2f2f2;
  --sep: #888888;
  --strong: #000000;
  --code-bg: transparent;
  --link-line: #999999;
}
header { border-bottom: 1px solid #111111; }
header p:first-of-type { color: #333333; font-weight: 500; letter-spacing: .02em; }
header a { color: inherit; }
h2 {
  margin-top: 10px;
  padding: 0 0 2px;
  border-left: 0;
  border-bottom: 1px solid #111111;
  color: #111111;
  letter-spacing: .12em;
}
h2 + h3, h2 + p, h2 + ul { margin-top: 5px; }
li::marker { color: #111111; }
code { padding: 0; }
""".strip(),
    "serif": """
/* 学术衬线：宋体 / Georgia，暖墨色，适合学术与研究岗位 */
:root {
  --accent: #3b332a;
  --ink: #1f1b17;
  --muted: #62594e;
  --line: #d8d0c4;
  --fs: 10.2pt;
  --page-bg: #f4f1eb;
  --sep: #a39888;
  --strong: #14110e;
  --code-bg: #efeae1;
  --link-line: #b7ab9c;
}
body {
  font-family: "Noto Serif CJK SC", "Source Han Serif SC", "Songti SC", "STSong", "SimSun",
    Georgia, "Times New Roman", serif;
  line-height: 1.6;
}
header { border-bottom: 1px solid var(--line); }
h1 { letter-spacing: .2em; text-indent: .2em; }
header p:first-of-type { color: var(--muted); font-weight: 600; letter-spacing: .04em; }
header a { color: var(--ink); }
h2 {
  padding-left: 0;
  border-left: 0;
  border-bottom: 1px solid var(--sep);
  color: var(--accent);
  letter-spacing: .14em;
}
h3.entry .entry-date { font-style: italic; }
""".strip(),
    "compact": """
/* 紧凑单页：更小字号与间距，适合内容较多的简历 */
@page { size: A4; margin: 10mm 12mm; }
:root {
  --accent: #0f6b5c;
  --ink: #1a2220;
  --muted: #56635f;
  --line: #d3dedb;
  --fs: 9.2pt;
  --page-bg: #edf3f1;
  --sep: #8fa8a2;
  --strong: #0c1513;
  --code-bg: #eef5f3;
  --link-line: #8fa8a2;
}
body { line-height: 1.42; }
.page { padding: 10mm 12mm; }
header { padding-bottom: 5px; }
h1 { font-size: 19pt; }
header p:first-of-type { font-size: 10.2pt; margin-top: 1px; }
header p:last-of-type { font-size: 8.8pt; margin-top: 2px; }
h2 { margin: 7px 0 2px; padding: 0 0 2px 6px; border-left-width: 3px; font-size: 11pt; }
h3 { margin: 4px 0 1px; }
p { margin: 1px 0; }
ul, ol { margin: 1px 0 2px; }
li { margin: 1px 0; }
li:last-child { margin-bottom: 2px; }
h2 + h3, h2 + p, h2 + ul { margin-top: 2px; }
code { padding: 0 2px; }
""".strip(),
}

THEMES = tuple(THEME_CSS)

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{title}}</title>
<style>
{{css}}
</style>
</head>
<body>
<main class="page">
{{body}}
</main>
</body>
</html>
"""
