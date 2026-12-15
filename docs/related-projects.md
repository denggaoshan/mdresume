# 相关开源项目

以下 Star 数与活跃度截至 **2026-12-15**（来自 GitHub API，会持续变化）。

## 1. Markdown 直接写 + 主题/模板

| 项目 | Star | 特点 |
| --- | --- | --- |
| [BingyanStudio/LapisCV](https://github.com/BingyanStudio/LapisCV) | 5.2k | CSS / MIT。Markdown 简历模板，VSCode / Typora / Obsidian 直接写并导出 PDF，中文支持好 |
| [mdnice/markdown-resume](https://github.com/mdnice/markdown-resume) | 2.0k | 在线 Markdown / 富文本简历排版，多模板（更新较少） |
| [youngyangyang04/Markdown-Resume-Template](https://github.com/youngyangyang04/Markdown-Resume-Template) | 1.1k | 大厂程序员 Markdown 简历模板，朴素实用 |
| [CodingDocs/typora-markdown-resume](https://github.com/CodingDocs/typora-markdown-resume) | 940 | Markdown 程序员简历模板 + Typora 主题 |
| [stick-i/markdown-resume-template](https://github.com/stick-i/markdown-resume-template) | 196 | Markdown + 少量 HTML/CSS，适合 Typora 使用 |

## 2. 代码化简历 / Resume as Code

| 项目 | Star | 技术栈 | 特点 |
| --- | --- | --- | --- |
| [reactive-resume/reactive-resume](https://github.com/reactive-resume/reactive-resume) | 46.6k | TypeScript / MIT | 功能最全的开源简历构建器：Web 编辑、多模板、可 Docker 自托管，导出 PDF / DOCX / Markdown / JSON |
| [RenderCV](https://github.com/rendercv/rendercv) | 18.1k | Python / MIT | YAML 写内容，一键生成排版精致的 PDF；适合用 Git 管理简历、像代码一样 review |
| [magic-resume](https://github.com/JOYCEQL/magic-resume) | 11.7k | TypeScript | 在线 AI 简历编辑器，实时预览、导出（许可证见仓库） |
| [OpenResume](https://github.com/xitanggg/open-resume) | 9.0k | TypeScript / AGPL-3.0 | 浏览器本地构建简历 + 导入旧简历做 ATS 解析检查（2024 年后基本停更） |
| [猫步简历 resume-design](https://github.com/Hacker233/resume-design) | 4.2k | Vue / MIT | 在线制作，导出 PDF / 图片 / JSON / Markdown，带 AI 生成与润色 |
| [木及简历 react-resume-site](https://github.com/hua1995116/react-resume-site) | 2.3k | TypeScript / GPL-3.0 | Markdown 在线简历工具，实时预览与多模板 |
| [YAMLResume](https://github.com/yamlresume/yamlresume) | 1.6k | TypeScript / MIT | YAML 简历，同一份源文件输出 PDF / DOCX / HTML |
| [JSON Resume](https://github.com/jsonresume/jsonresume.org) | 366（新 monorepo） | JSON / MIT | 简历 JSON 标准 + 主题生态 + registry；旧 CLI 仓库约 4.7k Star，已归档并入新仓库 |

## 3. 中文程序员模板与范例合集

| 项目 | Star | 特点 |
| --- | --- | --- |
| [geekcompany/ResumeSample](https://github.com/geekcompany/ResumeSample) | 28.4k | 各方向中文程序员简历模板（Java / 前端 / 算法 / 架构师等）与写法说明 |
| [dyweb/awesome-resume-for-chinese](https://github.com/dyweb/awesome-resume-for-chinese) | 8.9k | 适合中文的简历模板收集（LaTeX、HTML/JS 等） |
| [billryan/resume](https://github.com/billryan/resume) | 11.6k | LaTeX 中文简历模板，TeX / MIT |
| [hijiangtao/resume](https://github.com/hijiangtao/resume) | 3.8k | 个人中文简历 LaTeX 源码，TeX / MIT |
| [Awesome-CV](https://github.com/posquit0/Awesome-CV) | 29.1k | 经典英文 LaTeX 简历模板，LPPL-1.3c |

## 4. AI 辅助匹配与优化

| 项目 | Star | 特点 |
| --- | --- | --- |
| [Resume-Matcher](https://github.com/srbhr/Resume-Matcher) | 29.6k | Python / Apache-2.0。本地运行、可接多种 LLM，对比简历与 JD、给出关键词与改写建议 |

## 怎么选

- **想一条命令从 Markdown 出 PDF**：本项目的 `mdresume`；或 LapisCV（在 Typora / VSCode 里写完导出）。
- **想长期像维护代码一样维护简历**：`mdresume`（Markdown + CSS）、RenderCV（Python + YAML）或 YAMLResume（Node + YAML）。
- **想要图形界面、多模板、隐私可控**：Reactive Resume（可自托管）。
- **中文范例找灵感、看别人怎么写 bullet**：ResumeSample、awesome-resume-for-chinese。
- **投递前查 ATS 解析和 JD 匹配**：OpenResume（解析检查）、Resume-Matcher（JD 匹配优化）。
