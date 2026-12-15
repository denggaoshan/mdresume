"""默认主题（A4 打印样式）与 HTML 文档骨架。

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
}
* { box-sizing: border-box; }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body {
  margin: 0;
  background: #eef1f5;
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
a { color: inherit; text-decoration: none; border-bottom: 1px dotted #8a99aa; }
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
h3.entry .sep { color: #9aa7b5; font-weight: 400; padding: 0 5px; }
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
strong { font-weight: 700; color: #0f1419; }
ul, ol { margin: 2px 0 4px; padding-left: 1.35em; }
li { margin: 2px 0; padding-left: 1px; }
li::marker { color: var(--accent); }
ul { list-style: disc; }
code {
  font-family: "JetBrains Mono", "SFMono-Regular", Consolas, monospace;
  font-size: .92em;
  background: #f1f4f8;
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
