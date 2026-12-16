# 根据 JD 定制简历（可选功能）

`mdresume` 的核心仍然是把 Markdown 渲染成 PDF。`tailor` 是一组可选命令：把散落的项目经历维护成一个**项目库**，输入 JD 后自动做匹配、选材、改写、排版和事实审计，最后仍然交给原来的渲染管线出 PDF。

```text
me.yaml + projects.yaml（事实）
        │
        ▼
JD 分析 → 项目匹配 → 选材改写 → resume.md → mdresume 渲染 → resume.pdf
                         │
                         └→ 本地校验 + 模型语义核查 → audit.md
```

## 安装

```bash
pip install "mdresume-pdf[tailor]"
```

如果不使用定制命令，只做 Markdown → PDF 渲染，不需要安装这个 extra（核心渲染仍然零运行时依赖）。定制命令目前只需要额外安装 PyYAML；模型调用使用标准库 `urllib`。

从源码开发：

```bash
pip install -e ".[tailor]"
python -m unittest discover -s tests -v
```

## 快速开始

在准备存放个人资料的目录（例如 `~/job-search/`）里执行：

```bash
mdresume connect                 # 配置 OpenAI 兼容接口，并测试连通性
mdresume edit me                 # 首次会创建 me.yaml，用编辑器填写基本信息/教育/经历/技能
mdresume add                     # 交互添加一个项目
mdresume check                   # 校验 me.yaml 和 projects.yaml
mdresume match jd.txt            # 只看 JD 要求和项目匹配/缺口，不生成简历
mdresume tailor jd.txt --pages 2 # 生成简历 Markdown、PDF、匹配报告和审计报告
mdresume audit applications/某公司-某岗位-20261216
```

可以直接用仓库里的虚构示例试运行：

```bash
cd examples/tailor
mdresume check
mdresume tailor jd.txt --pages 2 --out /tmp/tailor-demo
```

## 模型配置：`mdresume connect`

支持任何 OpenAI 兼容的 `/chat/completions` 接口，不绑定厂商。

```bash
mdresume connect
mdresume connect --base-url https://api.deepseek.com/v1 --api-key sk-xxx --model deepseek-chat
mdresume connect --check     # 只检查已保存配置并发送最小请求
mdresume connect --reset     # 删除已保存配置
```

- 配置文件：`~/.config/mdresume/config.json`（文件权限 600；可用 `MDRESUME_CONFIG_DIR` 改配置目录）
- 交互输入 API Key 时不回显；本地模型可留空
- `--fast-model` 可选：JD 分析、匹配、语义核查优先使用这个较便宜的模型；改写和笔记提取使用默认模型
- 环境变量优先级高于配置文件：

| 环境变量 | 说明 |
| --- | --- |
| `MDRESUME_LLM_BASE_URL` | 例如 `https://api.openai.com/v1` 或 `http://localhost:11434/v1` |
| `MDRESUME_LLM_API_KEY` | API Key（本地模型可不设置） |
| `MDRESUME_LLM_MODEL` | 默认模型 |
| `MDRESUME_LLM_FAST_MODEL` | 可选，快速模型 |
| `MDRESUME_CONFIG_DIR` | 配置文件目录（测试/隔离用） |

> 模型调用只发送 JD、项目卡、经历概述、技能清单和生成草稿；**姓名、电话、邮箱等基本信息不会发给模型**，只在本地渲染 Markdown 时合并进去。不过发送给第三方接口的 JD 和项目信息仍受对方隐私政策约束，敏感项目请使用本地模型或自行脱敏。

## 工作目录

`mdresume` 的定制命令按以下顺序寻找工作目录：

1. 环境变量 `MDRESUME_WORKSPACE`
2. 从当前目录向上查找，直到找到 `me.yaml` 或 `projects.yaml`
3. 都没有时使用当前目录

```text
你的工作目录/
├── me.yaml                     # 基本信息、教育、工作经历、技能、荣誉
├── projects.yaml               # 所有项目卡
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
| `period` | 非工作项目必填 | `{start: "2025-01", end: present}`；工作项目默认继承经历时间，可单独填写 |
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
- 是否把低贡献级别写成高贡献级别（“主导/负责/独立”等）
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
- 模型适配只覆盖 OpenAI 兼容 `/chat/completions` 的常见响应格式；不依赖 JSON Schema/function calling，厂商特有字段不会使用。

## 退出码

| 返回码 | 含义 |
| --- | --- |
| `0` | 成功；或 `tailor`/`audit` 只有警告没有错误 |
| `1` | 参数、文件、配置、模型调用错误，或校验/审计存在错误 |
| `2` | 命令行用法错误（由 argparse 返回） |
