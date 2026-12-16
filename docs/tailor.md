# 按 JD 定制简历（可选功能）

`mdresume` 的核心仍然是把 Markdown 渲染成 PDF。`tailor` 是一组可选命令，用来维护一个人的简历资料，并根据 JD 生成针对性简历。

这里有两个不同层级的概念：

- **工程（workspace）**：一个人的完整简历资料目录，包含 `mdresume.json`、`me.yaml`、`projects.yaml`、`applications/`。工程可以用 `mdresume pack` 整体打包，在另一台机器用 `mdresume unpack` 读取。
- **项目（project）**：工程里 `projects.yaml` 中的一张**项目卡**，对应一段具体工作/个人/学术项目经历。`mdresume add` 添加的是项目，不是简历。

工程类似 Scrapy 的 project 目录；因为“项目”这个词已经用于简历里的项目卡，这里顶层容器统一叫“工程”，命令是 `startworkspace`。

```text
my-resume/                         ← 工程（一个人的简历信息）
├── mdresume.json                  # 工程元数据与格式版本
├── me.yaml                        # 基本信息、教育、工作经历、技能、荣誉
├── projects.yaml                  # 项目库（多张项目卡）
├── applications/                  # tailor 输出
└── .gitignore

projects.yaml 里的每一项             ← 项目（项目卡）：如“自研调度器”“SimQuota”
```

## 安装

```bash
pip install "mdresume-pdf[tailor]"
```

`tailor` extra 会额外安装 PyYAML（读写 `me.yaml` / `projects.yaml`）和 pypdf（从简历 PDF 提取文本）。如果系统有 `pdftotext`（poppler-utils），PDF 文本提取会优先使用它。

只做 Markdown → PDF 渲染不需要安装这个 extra，核心渲染仍然零运行时依赖。

从源码开发：

```bash
pip install -e ".[tailor]"
python -m unittest discover -s tests -v
```

## 快速开始

```bash
mdresume startworkspace my-resume    # 创建工程目录
cd my-resume

mdresume connect                     # 配置 OpenAI 兼容模型接口并测试连通性

# 录入资料，任选其一或组合：
mdresume import ~/old-resume.pdf     # 从已有简历 PDF 提取到当前工程
mdresume edit me                     # 手动填写 me.yaml
mdresume add                         # 交互添加项目卡

mdresume check                       # 校验资料与项目库
mdresume match jd.txt                # 只看 JD 要求和项目匹配/缺口
mdresume tailor jd.txt --pages 2     # 生成简历、PDF、匹配报告、审计报告

mdresume pack                        # 把整个工程打包成 zip，便于迁移
```

可以在任意目录查看工程或归档：

```bash
mdresume info                        # 查看当前工程
mdresume info ./my-resume            # 查看某个工程目录
mdresume info my-resume-...zip       # 查看某个工程归档（不解压）
```

`examples/tailor/` 是一个虚构的旧版资料目录（只有 `me.yaml`、`projects.yaml`，没有 `mdresume.json`），旧版目录仍可直接使用，打包时会自动在归档里补全元数据。可以这样试跑：

```bash
cd examples/tailor
mdresume check
mdresume pack /tmp/tailor-example.zip
mdresume unpack /tmp/tailor-example.zip /tmp/tailor-example
cd /tmp/tailor-example
mdresume tailor jd.txt --pages 2
```

## 工程：`startworkspace` / `pack` / `unpack` / `info`

### 创建工程

```bash
mdresume startworkspace <工程名> [目录]
```

- 默认在当前目录创建 `<工程名>/`；第二个参数可以指定目录（目标目录必须不存在，或存在且为空）。
- 生成文件：

```text
<目录>/
├── mdresume.json      # 工程元数据：format=mdresume-workspace, version=1, name, created_at
├── me.yaml            # 个人资料模板
├── projects.yaml      # 空项目库
├── applications/      # 输出目录
└── .gitignore
```

- `mdresume.json` 只记录工程元数据和格式版本；**API Key、模型配置不在工程里**，而是全局保存在 `~/.config/mdresume/config.json`，所以工程归档不会带走密钥（但工程里包含你的简历数据，请自行注意隐私）。

### 定位工程

定制命令（`import` / `add` / `list` / `edit` / `remove` / `check` / `match` / `tailor` / `pack` / `info`）都要求当前目录位于某个工程内：

1. 环境变量 `MDRESUME_WORKSPACE` 指定工程根目录
2. 否则从当前目录向上查找 `mdresume.json`
3. 找不到 `mdresume.json` 时，兼容旧版工作目录：向上查找 `me.yaml` 或 `projects.yaml`（`info` 会标记为旧版目录）
4. 都没有时提示先运行 `mdresume startworkspace` 或 `mdresume unpack`，不会在当前目录随意创建文件

`connect`、`startworkspace`、`unpack`、`audit <目录>` 不要求当前目录在工程中。

### 打包工程：`mdresume pack [输出]`

在工程目录（或子目录）内执行：

```bash
mdresume pack                                  # 默认放到工程父目录：<工程目录名>-mdresume-<YYYYMMDD>.zip
mdresume pack ~/backup/my-resume.zip           # 指定 .zip 文件路径
mdresume pack ~/backup/                        # 指定目录，文件名用默认名
```

归档是标准 zip，顶层是工程目录名，包含整个工程目录（包括 `applications/` 与备份文件）。默认会跳过：

- `.git/`、`__pycache__/`、`.pytest_cache/`、`.venv/`、`venv/` 等版本控制/缓存目录
- `.DS_Store`、`Thumbs.db`、`*.pyc`、`*.pyo`
- `.mdresume.zip`、`*-mdresume-*.zip` 以及当前正在生成的归档文件本身
- 符号链接（会在输出中提示已跳过）

旧版目录（没有 `mdresume.json`）打包时，会在归档里补一份 `mdresume.json`，不会修改原目录。

### 读取/迁移工程：`mdresume unpack <归档.zip> [目录]`

```bash
mdresume unpack ~/backup/my-resume.zip              # 在当前目录创建归档里的顶层目录
mdresume unpack ~/backup/my-resume.zip ~/work/cv     # 解压到指定目录
cd my-resume                                         # 之后照常使用其它命令
mdresume info
mdresume check
```

- 解压前会校验归档：只允许单个顶层工程目录、`mdresume.json` 必须存在且 format/version 合法。
- 拒绝绝对路径、`..`、反斜杠、盘符、符号链接、加密条目、文件/目录路径冲突、超过限制的文件数量或解压体积。
- 目标目录已存在时直接报错，不会覆盖已有目录。
- 解包后的目录是完整的 mdresume 工程，可以继续用 `import` / `add` / `match` / `tailor` / `pack` 等命令；`applications/` 里的历史生成结果也会保留。

### 查看工程信息：`mdresume info [路径]`

不传路径时查看当前工程：工程名、类型/格式版本、创建时间、校验状态、工作经历/项目/生成记录数量、模型配置是否已设置（不显示 API Key）。

传工程目录 `.zip` 时只读取归档摘要，不解压：工程名、顶层目录、创建时间、文件数量/体积，以及是否包含 `me.yaml`、`projects.yaml`、`applications/`。

## 从已有简历 PDF 导入：`mdresume import <resume.pdf>`

在工程目录里执行：

```bash
mdresume import ~/old-resume.pdf              # 默认合并进当前工程，保存前预览并确认
mdresume import ~/old-resume.pdf --yes        # 跳过确认
mdresume import ~/old-resume.pdf --merge      # 显式合并（默认行为）
mdresume import ~/old-resume.pdf --replace    # 用 PDF 提取结果覆盖 me.yaml / projects.yaml
```

### 工作方式

1. **提取 PDF 文本**：优先调用 `pdftotext -layout -enc UTF-8`，否则使用 `pypdf`。目前只支持文本型 PDF；扫描件/纯图片 PDF 没有可提取文字，不支持 OCR，会明确报错。
2. **模型整理**：把提取出的文本发给模型，整理成 `me.yaml`（基本信息、教育、工作经历、技能、荣誉）和 `projects.yaml`（项目卡）结构，并在本地校验字段。
3. **预览确认**：打印写入后的姓名、提取到的经历/技能/项目数量，以及 PDF 中提取到的项目列表；确认后才写入。
4. **安全备份**：写入前把现有的 `me.yaml`、`projects.yaml` 复制为 `*.bak-YYYYmmdd-HHMMSS`（已存在则追加 `-2` 等），然后才覆盖/合并写入。

### 合并模式（默认）

- 适合“工程里已经有一些资料，再把旧 PDF 里的内容补进来”。
- 已有非空字段保留：`basics.name` / `subtitle` 已有值不覆盖，`contacts` 去重追加。
- 教育按 `(school, degree, period)` 去重追加；经历按 `id` 去重，已有同 id 的经历跳过；项目按 `id` 去重，已有同 id 的项目跳过。
- 技能按分组名合并条目（去重）；荣誉去重追加。
- 如果现有 `me.yaml` / `projects.yaml` 有校验错误，默认合并会拒绝执行，避免把不完整的数据重写掉；先运行 `mdresume check` 修复，或用 `--replace`（会先备份）。

### 覆盖模式：`--replace`

- 直接用 PDF 提取结果替换 `me.yaml` 和 `projects.yaml`（仍会先备份原文件）。
- `applications/` 里的历史生成结果不受影响。

### 提取时的保守规则

- 只整理 PDF 中明确出现的内容，不补数字、技术、职责或链接。
- 工作项目按标题/条目拆成项目卡，并关联到经历 id；独立的项目经历归为 `personal` 或 `academic`。
- 贡献级别只在原文有明确表述时推断：主导/牵头/带领 → `led`，负责/独立负责 → `owned`，核心参与 → `core`，参与/协助 → `participated`；没有明确表述时默认 `core`。
- 非工作项目没有日期时省略 `period`（会给出警告，简历中不显示日期），不编造时间。
- 模型仍可能误判贡献级别、时间、项目拆分或技能分组；导入后请运行 `mdresume check`、`mdresume list`，必要时用 `mdresume edit` 打开 YAML 校对。
- PDF 文本最多 60000 字符；过大或明显不是简历的文件会被拒绝。

## 模型配置：`mdresume connect`

支持任何 OpenAI 兼容的 `/chat/completions` 接口，不绑定厂商。

```bash
mdresume connect
mdresume connect --base-url https://api.deepseek.com/v1 --model deepseek-chat
mdresume connect --check     # 只检查已保存配置并发送最小请求
mdresume connect --reset     # 删除已保存配置
```

- 配置文件：`~/.config/mdresume/config.json`（权限 600；可用 `MDRESUME_CONFIG_DIR` 改目录）
- 交互输入 API Key 时不回显；本地模型可留空
- `--fast-model` 可选：JD 分析、匹配、语义核查优先使用这个较便宜的模型；改写、导入和笔记提取使用默认模型
- 网络临时错误（分块响应中断 `IncompleteRead`、连接重置、超时、HTTP 408/429/5xx、响应体不是合法 JSON）最多尝试 3 次；仍失败时给出可读错误而不是抛出 Python 堆栈
- 环境变量优先级高于配置文件：

| 环境变量 | 说明 |
| --- | --- |
| `MDRESUME_LLM_BASE_URL` | 例如 `https://api.openai.com/v1` 或 `http://localhost:11434/v1` |
| `MDRESUME_LLM_API_KEY` | API Key（本地模型可不设置） |
| `MDRESUME_LLM_MODEL` | 默认模型 |
| `MDRESUME_LLM_FAST_MODEL` | 可选，快速模型 |
| `MDRESUME_CONFIG_DIR` | 配置文件目录（测试/隔离用） |
| `MDRESUME_WORKSPACE` | 指定当前工程根目录（不设置时向上查找工程） |

> **隐私边界**：`match`、`tailor`、`audit` 的提示词只包含 JD、项目卡、经历概述、技能清单和生成草稿/来源，**姓名、电话、邮箱等 `basics` 不会发给模型**，只在本地渲染 Markdown 时合并。但 `mdresume import` 例外：它会把 PDF 提取出的整份文本（包含姓名、联系方式和履历）发给模型来提取资料；如果介意，请先用本地模型，或手动去掉敏感信息后再导入。发送给第三方接口的内容仍受对方隐私政策约束。

## 工程目录与文件

```text
你的工程目录/
├── mdresume.json               # 工程元数据与格式版本
├── me.yaml                     # 基本信息、教育、工作经历、技能、荣誉
├── projects.yaml               # 所有项目卡
├── .gitignore
└── applications/
    └── 某公司-某岗位-20261216/
        ├── resume.md           # 可直接交给 mdresume 的 Markdown
        ├── resume.pdf          # --no-pdf 时不生成
        ├── resume.html         # 仅在 tailor 时加 --html
        ├── jd.txt
        ├── jd_analysis.json    # JD 拆解结果
        ├── match.json          # 匹配矩阵、项目排序、缺口
        ├── match.md            # 匹配报告
        ├── draft.json          # 选材与改写草稿（审计依据）
        ├── profile.snapshot.json # 生成时的 me/projects 快照
        ├── state.json          # 页数、主题等元数据
        ├── audit.json          # 机器可读审计结果
        └── audit.md            # 给本人看的审计报告（含事实来源映射）
```

`import` / 合并前的备份文件为 `me.yaml.bak-YYYYmmdd-HHMMSS`、`projects.yaml.bak-YYYYmmdd-HHMMSS`，留在工程根目录并会随 `pack` 一起打包。

### `me.yaml`

```yaml
basics:
  name: 林舟
  subtitle: 北京 · 平台工程
  contacts:
    - "138-0000-0000"
    - lin.zhou@example.com
    - text: GitHub
      url: https://github.com/example

education:
  - school: 示例大学
    location: 北京
    degree: 计算机科学硕士
    period: 2017–2019

experiences:
  - id: alpha
    company: 甲公司
    unit: 算力平台          # 可选
    role: 高级工程师
    location: 北京          # 可选
    period: { start: "2024-07", end: present }   # 至今写 present
    overview:                # 可选：角色级概述，必须是自己确认过的事实
      - 负责算力池规划与调度，服务千卡级 GPU 池。
    metrics:                 # 可选
      - label: 日任务吞吐
        value: 50 万 → 500 万
        scope: 仿真平台       # 可选

skills:
  - group: 平台与云原生
    items: [Kubernetes, Prometheus, Grafana]

honors:
  - 最佳新人奖
```

- 姓名、公司、职位、时间等只在 `me.yaml` 维护一份；工作项目通过 `experience` 引用经历 id。
- `skills` 是经过本人确认的技能清单，模型只能从里面选择、重排、分组，不能改写条目或新增技能。如果 `skills` 为空，会从所选项目的 `tech` 自动汇总一组“相关技术”。

### `projects.yaml`：项目卡字段

项目是维护和生成的基本单位，不是“简历段落”。

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `id` | 是 | 唯一稳定标识，小写字母/数字/短横线，如 `alpha-scheduler` |
| `name` | 是 | 项目名称 |
| `kind` | 是 | `work` / `personal` / `academic` |
| `experience` | 工作项目必填 | 引用 `me.yaml` 中的经历 id；个人/学术项目不要填 |
| `period` | 建议 | `{start: "2025-01", end: present}`；工作项目默认继承经历时间，可单独填写；非工作项目有日期时填写，缺失会给出警告，简历中不显示该项目时间 |
| `ownership` | 是 | `led`（主导）/ `owned`（负责）/ `core`（核心参与）/ `participated`（参与） |
| `summary` | 是 | 一句话说明项目是什么，不写成果 |
| `background` | 否 | 背景、约束和目标 |
| `actions` | 是 | 至少一条原子动作/负责范围；元素可以是字符串，或 `{text, ownership}` 覆盖这一条的贡献级别 |
| `results` | 否 | 定性结果 |
| `metrics` | 否 | `{label, value, scope?}`，`value` 保留原始写法（如 `50 万 → 500 万`、`>80%`） |
| `tech` | 建议 | 具体技术/工具/平台，用于硬技能匹配和技能汇总 |
| `themes` | 建议 | 能力/领域标签，如“资源调度”“可观测性” |
| `links` | 否 | `{label, url}`，只放公开展示的链接，一般用于个人/学术项目 |

`ownership` 每上升一级，可使用的措辞更强：`participated` 只能写“参与/协助/配合”；`core` 不要写“主导/负责/独立”；`owned` 不要写“主导/牵头/带领”；只有 `led` 可以使用最高级别措辞。原始 action 文本本身包含某个词时可以保留原词，但审计会核对来源。

## 添加和管理项目

```bash
mdresume add                    # 交互填写：类型、所属经历（可新建经历）、名称、贡献级别、动作、结果、指标、标签
mdresume add notes.md           # 把零散项目笔记交给模型整理成项目卡草稿，确认后保存
cat notes.md | mdresume add -   # 从标准输入读笔记
mdresume add --file card.yaml --yes      # 导入一张/多张项目卡 YAML，不调用模型
mdresume list                   # 查看项目库
mdresume list --json            # 机器可读输出
mdresume edit                   # 用 $EDITOR / $VISUAL 编辑 projects.yaml
mdresume edit me                # 编辑 me.yaml（不存在时创建模板）
mdresume edit <项目ID>          # 校验项目存在后打开 projects.yaml
mdresume remove <项目ID>        # 删除项目（--yes 跳过确认）
```

`add notes.md` 只整理笔记里明确写出的内容，不补数字/技术/职责；`ownership` 不明确时默认为 `core`。新公司/新经历会作为 `new_experience` 一并预览并保存到 `me.yaml`。`--file` 导入工作项目时要求对应经历已经在 `me.yaml` 中。

## 匹配与生成

### `mdresume match jd.txt`

只运行“JD 拆解 + 项目匹配”，不生成简历，也不修改任何文件（除非 `-o` 保存报告）。

- 输出：需求表（必须/优先/加分 + 原文依据）、每条要求的匹配项目与强弱、项目相关度排序、缺口清单
- 匹配程度只有三档：`strong`（强匹配）、`partial`（部分匹配）、`gap`（缺口）
- 缺口只进入报告，不会变成简历内容

### `mdresume tailor jd.txt`

```bash
mdresume tailor jd.txt                       # 目标 2 页，默认输出到 applications/<公司或岗位>-<日期>/
mdresume tailor jd.txt --pages 1 --theme compact
mdresume tailor jd.txt --out out/某岗位 --no-pdf
mdresume tailor jd.txt --review              # 匹配后暂停，确认匹配结果再生成
mdresume tailor jd.txt --html                # 同时保留 resume.html
```

- `--pages 1|2`：给模型的篇幅预算（个人优势条数、要点总数），**不保证硬性页数**。渲染后优先用 `pdfinfo`、其次统计 PDF 页面对象得到实际页数；超出目标会在审计中给出 `page_overflow` 警告，需要自己删减要点或调整主题/页边距。
- `--theme`、`--css`、`--backend`、`--browser` 含义与普通渲染命令一致，直接复用原渲染管线。
- `--review` 需要交互终端；非交互环境会报错而不是自动确认。
- 目前输出语言固定为中文，尚未实现英文/双语简历生成。

## 审计：`mdresume audit <目录>`

```bash
mdresume audit applications/某公司-某岗位-20261216
mdresume audit applications/某公司-某岗位-20261216 --no-llm   # 只做本地校验
```

### 本地确定性校验（零模型调用）

每条生成内容都带事实来源（`项目 id:a1` 表示第 1 条 action，`r1` 第 1 条 result，`m1` 第 1 条指标，`summary`/`bg`，经历为 `experience:<id>:o1` 等）。本地校验检查：

- 引用的项目和事实编号是否存在，要点是否缺少来源
- 数字与单位（如 `50 万`、`20%`、`10 万核`）是否都能在引用的来源里找到；忽略 `P0`、`K8s`、`GPT-4` 这类名称中的数字
- 英文技术词是否出现在资料库中（不能凭空多出 JD 里提到但自己没做过的技术）
- 是否把低贡献级别写成高贡献级别（“主导/负责/独立/牵头/带领/主持”等）
- 技能条目是否逐字来自 `me.yaml` 的 `skills`（或回退时来自所选项目的 `tech`）
- 个人优势、经历概述中的数字、技术词、贡献级别是否超出对应来源
- PDF 页数是否超过目标页数（`pdfinfo` 不可用时尝试简单页面对象统计；不确定则跳过）

### 模型语义核查

本地规则之外，再把每条内容和它的来源事实交给模型逐条判断：`supported`（有依据）、`partial`（部分夸大/范围扩大，警告）、`unsupported`（缺乏依据，错误）。

- `tailor` 末尾自动执行语义核查；`audit` 默认也会执行（需要模型配置），加 `--no-llm` 可关闭
- 语义核查调用失败只记为警告并跳过，不会伪造通过结果；`semantic_partial` 是警告，`semantic_unsupported` 是错误
- 只要存在错误，`tailor` / `audit` 返回码为 1；警告不改变返回码
- 结果写入 `audit.json` 和 `audit.md`，后者包含逐条事实来源映射和 JD 要求覆盖表

### 已知限制

- `audit` 审计的是生成时的 `draft.json` 和 `profile.snapshot.json`，**不会重新解析手改后的 `resume.md`**。如果你手动改了 `resume.md`，请自行核对，或重新运行 `tailor`。
- 本地校验是规则型的，语义核查依赖模型判断，都可能漏报或误报；最终投递前请本人通读确认，尤其是有数字、职级和归属的句子。
- `--pages` 只是生成预算，超出页数只警告，不会自动删减已生成的简历。
- 匹配和改写只使用项目库里的内容；项目库本身是否真实、完整由维护者负责。
- PDF 导入只支持文本型 PDF，不支持扫描件 OCR；提取结果可能有时序、贡献级别、项目拆分等误判，必须由本人校对。
- 模型适配只覆盖 OpenAI 兼容 `/chat/completions` 的常见响应格式；不依赖 JSON Schema/function calling，厂商特有字段不会使用。

## 退出码

| 返回码 | 含义 |
| --- | --- |
| `0` | 成功；或 `tailor`/`audit` 只有警告没有错误 |
| `1` | 参数、文件、配置、模型调用错误，或校验/审计存在错误 |
| `2` | 命令行用法错误（由 argparse 返回） |
