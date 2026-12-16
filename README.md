# mdresume

把 Markdown 简历一键渲染成 A4 PDF 的命令行工具与 Python 库；也可以维护一个项目库，输入 JD 后自动生成针对性的简历并做事实审计。

[![CI](https://github.com/denggaoshan/mdresume/actions/workflows/ci.yml/badge.svg)](https://github.com/denggaoshan/mdresume/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/mdresume-pdf.svg)](https://pypi.org/project/mdresume-pdf/)
![Python](https://img.shields.io/badge/Python-3.9%2B-3776ab?logo=python&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green.svg)

- **核心渲染零运行时依赖**：只需 Python ≥ 3.9，默认调用本机 Chrome / Chromium / Edge（自动探测 Linux / macOS / Windows）把 HTML 打印成 PDF。
- **可选 WeasyPrint 后端**：机器上没有浏览器时，`pip install "mdresume-pdf[weasy]"` 即可纯 Python 出 PDF。
- **一条命令**：`mdresume resume.md` → 同目录生成 `resume.pdf`。
- **4 种内置风格**：`default`（经典蓝）、`mono`（黑白朴素）、`serif`（学术衬线）、`compact`（紧凑单页），`--theme` 一键切换。
- **单一源文件**：日常只改 `resume.md`，排版由主题 CSS 负责；`--css` 可追加自定义样式覆盖。
- **可选 AI 定制简历**：安装 `pip install "mdresume-pdf[tailor]"` 后，用 `me.yaml` + `projects.yaml` 维护事实，`mdresume tailor jd.txt` 自动匹配 JD、选材改写、生成 PDF 和事实审计报告。详见 [docs/tailor.md](docs/tailor.md)。

## 示例

`examples/` 下是虚构的示例简历与项目库（简历成品为 A4 单页，已实际渲染校验）：

| 文件 | 说明 |
| --- | --- |
| [`examples/resume.md`](examples/resume.md) | 示例源文件 |
| [`examples/resume.pdf`](examples/resume.pdf) | 生成的 PDF 成品（`default` 风格） |
| [`examples/resume.html`](examples/resume.html) | 生成的 HTML（与 PDF 对应） |
| [`examples/custom.css`](examples/custom.css) | `--css` 自定义主题示例 |
| [`examples/themes/`](examples/themes/) | `mono` / `serif` / `compact` 风格预览 PDF |
| [`examples/tailor/`](examples/tailor/) | 虚构的项目库示例：`me.yaml`、`projects.yaml`、`jd.txt`（供定制简历命令试跑） |

重新生成示例：

```bash
mdresume examples/resume.md -o examples/resume.pdf --html
```

## 安装

直接从 PyPI 安装：

```bash
pip install mdresume-pdf
```

PyPI 发行包名是 `mdresume-pdf`，安装后的命令仍是 `mdresume`（也可用 `python -m mdresume`）。

可选：使用 WeasyPrint 后端（拉取 `weasyprint>=60`，Linux 上还需要 pango 等系统库，见 [WeasyPrint 文档](https://doc.courtbouillon.org/weasyprint/stable/first_steps.html)）：

```bash
pip install "mdresume-pdf[weasy]"
```

可选：根据 JD 生成针对性简历（`connect` / `add` / `match` / `tailor` / `audit` 等命令，仅额外依赖 PyYAML，模型走 OpenAI 兼容接口）：

```bash
pip install "mdresume-pdf[tailor]"
```

两个 extra 可以一起安装：`pip install "mdresume-pdf[weasy,tailor]"`。

<details>
<summary>从源码安装（开发 / 最新未发布代码）</summary>

```bash
# 从仓库安装（建议先建虚拟环境）
pip install .

# 可编辑安装：改代码即时生效
pip install -e .

# 需要定制简历命令时安装 tailor extra
pip install -e ".[tailor]"

# 直接安装 GitHub 上的最新代码
pip install git+https://github.com/denggaoshan/mdresume.git
```

</details>

## 快速开始

```bash
mdresume init my-resume.md      # 生成一份可编辑的示例模板
mdresume my-resume.md           # 同目录生成 my-resume.pdf
```

### 可选：根据 JD 生成针对性简历

先安装 `pip install "mdresume-pdf[tailor]"`，然后在自己的工作目录里维护项目库，而不是维护多份简历：

```bash
mdresume connect                 # 配置 OpenAI 兼容接口并测试连通性
mdresume edit me                 # 首次会创建 me.yaml：基本信息、教育、经历、技能
mdresume add                     # 交互添加一个项目（也可 add notes.md 从笔记提取）
mdresume check                   # 校验 me.yaml 和 projects.yaml
mdresume match jd.txt            # 只分析 JD、匹配项目和缺口
mdresume tailor jd.txt --pages 2 # 生成 resume.md、resume.pdf、match.md 和 audit.md
mdresume audit applications/某公司-某岗位-20261216
```

核心思路：`projects.yaml` 里每张项目卡只记录事实（背景、动作、结果、指标、技术、方向、贡献级别），模型按 JD 选材改写，每条生成内容都映射回事实来源；本地规则 + 模型二次核查会检查数字、技术词、贡献级别和技能是否超出资料库，超出就以错误报告并返回非零退出码。

完整说明（项目卡字段、`me.yaml` 格式、模型配置、输出文件和审计规则）见 **[docs/tailor.md](docs/tailor.md)**。

## 命令行用法

```bash
mdresume init my-resume.md               # 生成一份可编辑的示例模板
mdresume my-resume.md                    # 同目录生成 my-resume.pdf
mdresume my-resume.md -o 岗位-姓名.pdf    # 指定输出文件
mdresume my-resume.md -o out/ --html     # 输出到目录，并保留 out/my-resume.html
mdresume my-resume.md --theme mono        # 使用黑白朴素风格
mdresume my-resume.md --css my-theme.css  # 追加自定义 CSS 覆盖主题样式
mdresume my-resume.md --backend weasyprint   # 强制用 WeasyPrint
mdresume my-resume.md --browser /path/to/chrome
mdresume --version

# 定制简历（需安装 tailor extra）
mdresume connect                         # 配置 OpenAI 兼容接口
mdresume add [notes.md]                  # 添加项目；传入笔记文件则用模型整理
mdresume add --file card.yaml --yes      # 导入项目卡 YAML
mdresume list / remove / edit / check    # 管理并校验项目库
mdresume match jd.txt -o report.md       # 只分析 JD 与项目匹配
mdresume tailor jd.txt --pages 2         # 生成针对性简历、PDF 与审计
mdresume audit applications/<目录>        # 重新审计（--no-llm 只做本地校验）
```

也可以用 `python -m mdresume ...` 运行。安装后在任意目录可用；在仓库目录里未安装时可用 `PYTHONPATH=src python3 -m mdresume ...` 直接跑源码。

### 参数

| 参数 | 说明 |
| --- | --- |
| `input` | 输入 Markdown 文件（`.md` / `.markdown`，UTF-8） |
| `-o, --output PDF` | 输出 PDF 路径或目录；默认与输入同目录同名 |
| `--html [PATH]` | 同时保留 HTML；不写 PATH 则与 PDF 同目录同名 |
| `--css FILE` | 追加自定义 CSS 文件（在主题之后，可覆盖样式变量） |
| `--theme {default,mono,serif,compact}` | 内置风格，默认 `default`：经典蓝 |
| `--backend {auto,chrome,weasyprint}` | 渲染后端，默认 `auto`：优先本机浏览器，其次 WeasyPrint |
| `--browser PATH` | 指定 Chrome / Chromium / Edge 可执行文件；也可用环境变量 `MDRESUME_BROWSER` / `CHROME` / `CHROME_PATH` |
| `-V, --version` | 显示版本 |

`mdresume init [PATH] [-f]`：生成示例模板（默认 `./resume.md`），目标已存在时需加 `--force`。

### 内置风格

用 `--theme` 选择，同一份 `resume.md` 可直接输出不同风格：

| 主题 | 说明 | 预览 |
| --- | --- | --- |
| `default` | 经典蓝：蓝色标题、浅灰分隔线，适合大多数岗位 | [`examples/resume.pdf`](examples/resume.pdf) |
| `mono` | 黑白朴素：纯黑白灰、无彩色强调，打印 / 投递最稳妥 | [`examples/themes/mono.pdf`](examples/themes/mono.pdf) |
| `serif` | 学术衬线：宋体 / Georgia、暖墨色，适合学术与研究岗位 | [`examples/themes/serif.pdf`](examples/themes/serif.pdf) |
| `compact` | 紧凑单页：字号与间距更小、墨绿点缀，适合内容较多的简历 | [`examples/themes/compact.pdf`](examples/themes/compact.pdf) |

```bash
mdresume resume.md --theme mono -o resume.pdf
```

### 自定义样式

`--css` 的内容会追加在主题之后（因此优先级高于 `--theme`），只覆盖几个变量就能换配色和字号（可直接使用 [`examples/custom.css`](examples/custom.css)）：

```css
:root {
  --accent: #8a1f2d;   /* 主题色 */
  --fs: 9.6pt;         /* 正文字号；内容多时调小可压回一页 */
}
@page { size: A4; margin: 12mm 14mm; }
```

## 作为 Python 库

```python
from mdresume import MdResumeError, export_pdf, generate, render_html

# 一步到位：markdown 文件 -> pdf（可选保留 html、追加 css、选择主题、指定浏览器）
pdf_path = generate("resume.md", "out/岗位-姓名.pdf", html_path="out/resume.html", theme="mono")

# 只想要 HTML 字符串
html = render_html(open("resume.md", encoding="utf-8").read(), theme="serif", extra_css=":root { --accent: #8a1f2d; }")

# 已有 HTML 字符串 -> PDF
export_pdf(html, "out/cv.pdf", backend="auto", base_url=".")
```

| API | 说明 |
| --- | --- |
| `generate(input_md, output_pdf=None, *, html_path=None, css=None, theme="default", backend="auto", browser=None) -> Path` | 高层入口：读取 `.md` 并生成 PDF，返回 PDF 路径；`html_path=""` 表示与 PDF 同目录同名保留 HTML |
| `render_html(markdown_text, extra_css="", theme="default") -> str` | Markdown 文本 → 完整 HTML 文档 |
| `export_pdf(html_text, pdf_path, *, base_url=None, backend="auto", browser=None) -> Path` | HTML 文本 → PDF |
| `find_browser(explicit=None) -> str \| None` | 查找本机可用浏览器 |
| `STARTER_MD` | `init` 使用的示例模板文本 |
| `THEMES` | 内置主题名元组：`("default", "mono", "serif", "compact")` |
| `MdResumeError` | 可预期的用户侧错误（文件不存在、找不到渲染引擎、未知主题等） |

## 写法约定

- `# 姓名` 之后、第一条 `---` 之前的内容渲染为居中头部（副标题 + 联系方式）。
- `## 标题` 是模块名。
- `### 公司｜职位｜时间`：用全角 `｜` 分隔，最后一段为日期（`2023.07 – 至今`、`2017.09 – 2021.06`、`2023` 等）时自动右对齐，例如 `### 某公司｜后端工程师｜2021.07 – 2023.06`。
- 支持段落、无序 / 有序列表、`**加粗**`、`[文字](https://链接)`、`` `行内代码` ``、`---` 分隔线；HTML 会被转义。
- 想压缩到一页：优先删减 bullet / 精简措辞，再试试 `--theme compact`、调小 `--fs`（默认 `10pt`）或略减页边距。当前示例在 4 种风格下都正好一页。

### 内容建议

- 每条经历尽量写成「做了什么 + 怎么做 + 量化结果」，例如「P99 延迟从 820ms 降至 180ms」。
- 应届生 / 转行者可把「项目经历」和「专业技能」放到「工作经历」之前。
- 示例中的姓名、公司、联系方式和数字都是占位，务必换成真实且经得起追问的数据。
- 一页优先；超过 5 年经验可放到两页，但第二页不要只剩一两行。

## 项目结构

```text
.
├── .github/workflows/
│   ├── ci.yml            # 推送 / PR 时跑测试与打包检查
│   └── publish.yml       # GitHub Release 时发布到 PyPI
├── docs/
│   ├── related-projects.md   # 相关开源项目对比
│   └── tailor.md         # 根据 JD 定制简历：字段、命令、审计规则
├── examples/
│   ├── resume.md         # 示例简历源文件
│   ├── resume.pdf        # 生成的 PDF 成品（default）
│   ├── resume.html       # 生成的 HTML
│   ├── custom.css        # 自定义主题示例
│   ├── themes/           # mono / serif / compact 风格预览 PDF
│   └── tailor/           # 虚构项目库示例：me.yaml / projects.yaml / jd.txt
├── src/mdresume/
│   ├── __init__.py       # 公开 API
│   ├── __main__.py       # python -m mdresume
│   ├── cli.py            # 命令行入口与命令分发
│   ├── api.py            # generate()
│   ├── render.py         # Markdown 子集 → HTML
│   ├── theme.py          # 默认主题、内置风格 CSS 与 HTML 骨架
│   ├── pdf.py            # Chrome / WeasyPrint 后端与浏览器探测
│   ├── template.py       # init 用的示例模板
│   ├── errors.py
│   └── tailor/           # 可选 AI 定制简历（不导入核心渲染）
│       ├── cli.py        # connect/add/list/edit/remove/check/match/tailor/audit
│       ├── config.py     # OpenAI 兼容配置（config.json + 环境变量）
│       ├── llm.py        # 标准库 /chat/completions 客户端与 JSON 重试
│       ├── schema.py     # me / projects / 草稿校验与规范化
│       ├── storage.py    # 工作目录、YAML 原子读写
│       ├── prompts.py    # 提示词
│       ├── engine.py     # JD 分析、匹配、草稿、语义核查、笔记提取
│       ├── pipeline.py   # tailor 流程与产物落盘
│       ├── render.py     # 草稿 → mdresume 约定的 Markdown / 匹配报告
│       └── audit.py      # 本地确定性校验 + 语义核查合并与报告
├── tests/
│   ├── test_mdresume.py  # 渲染、主题、PDF、原 CLI
│   └── test_tailor.py    # 项目库、匹配、生成、审计、新命令（模型全部 mock）
├── pyproject.toml
├── LICENSE
└── README.md
```

## 开发与测试

```bash
pip install -e ".[tailor]"                 # 跑完整测试需要 PyYAML（tailor extra）
python3 -m unittest discover -s tests -v   # 无渲染引擎时自动跳过 PDF 用例；模型调用用 mock / 本地 stub
python3 -m pip install build twine
python3 -m build                           # 可选：构建 wheel / sdist 到 dist/
```

CI 在每次 push / PR 时运行（Python 3.9–3.13），并检查构建出的 wheel / sdist。

### 发布到 PyPI（可选）

仓库通过 GitHub Actions + PyPI Trusted Publishing 发布，无需在仓库保存 API token：

1. 在 PyPI 账号中为该项目配置 Trusted Publisher（工作流文件 `publish.yml`，环境名 `pypi`）。
2. 在 GitHub 上创建 Release（例如 tag `v0.2.0`）并发布，`publish.yml` 会自动构建并上传到 PyPI。

也可以手动上传本地构建产物：

```bash
python3 -m twine upload dist/*
```

## 相关项目

与 LapisCV、RenderCV、Reactive Resume、Resume-Matcher 等同类项目的对比与选型建议见 [`docs/related-projects.md`](docs/related-projects.md)。

## License

MIT
