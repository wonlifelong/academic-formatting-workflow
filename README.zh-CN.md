# PaperLint

**告诉智能体你想投哪本期刊，剩下的排版工作交给 PaperLint。**

[English](README.md) · [真实指南示例](examples/venue/README.md) · [安装](#安装) · [本地实操](#quick-start)

把下面这段话发给能联网的智能体，换成你的期刊名即可。第一步不用发送论文。

> 我要向 PLOS ONE 初投一篇研究论文。请先阅读 https://github.com/wonlifelong/academic-formatting-workflow 的 AGENTS.md 和 PaperLint Skill，查阅期刊官网最新投稿指南。给出来源链接，把能自动排版的要求和需要我手动核对的项目分开。先给我规则草稿，不要上传或修改论文。

投会议时加上**年份、赛道、双盲初稿或录用终稿**。例如“我要投某会议 2027 年主会长文，准备双盲初稿”。

以 [PLOS ONE 官方指南](https://journals.plos.org/plosone/s/submission-guidelines) 为例，智能体可以先整理出正文双倍行距的候选规则，同时提醒你核对单栏、页码与连续行号。官网没有指定唯一字号，就不应替你选一个。[查看原文摘录和草稿生成过程](examples/venue/README.md)

网页检索由智能体完成，PaperLint 在本地处理规则和 Word 文件。只能聊天的智能体可以交付带出处的清单。实际排版还需要本地 CLI 或 MCP、你确认规则，以及预览后的写入批准。

## 同一篇 Word 论文，换两种版式

下面演示两套自定义规则，不套用上面的 PLOS ONE 指南。[查看原稿](examples/submission/draft.png)

假设期刊编辑要求双倍行距，方便逐行审稿。会议只收一页短文，希望正文紧凑、标题居中。拿同一份[城市树荫与路面温度的模拟稿](examples/submission/draft.docx)，换一份规则文件，看看表 1 和第二节分别移到了哪里。

| 期刊审稿版 · [下载 Word](examples/submission/journal.docx) | 会议短文版 · [下载 Word](examples/submission/conference.docx) |
| --- | --- |
| ![期刊稿，正文双倍行距，题注左对齐](examples/submission/journal.png) | ![会议稿，正文单倍行距，标题与题注居中](examples/submission/conference.png) |
| 12 磅正文，首行缩进 24 磅，四边留白 3 厘米 | 10 磅正文，两端对齐，四边留白 2 厘米 |
| [查看期刊规则](examples/submission/journal.yaml) | [查看会议规则](examples/submission/conference.yaml) |

两图均由本机 Microsoft Word 导出，按相同比例截取第一页上部。稿件数据为虚构，两套版式均为教学示例。**PaperLint 默认离线运行，无需 API Key。**

> **要投双栏会议？** 先从主办方下载 Word 模板，保留原有分节、栏宽和作者区。PaperLint 当前不会把单栏稿自动转换为双栏，也不会自动压到指定页数。对已排好版的模板，先只检查正文，避免全局改动页边距。

## 使用前请阅读

> **本项目处于预发布阶段，请在副本上操作并单独备份原稿。** 工具可能漏检、误报或产生意外版式。完整性检查通过只代表报告中已执行的结构检查通过。提交前请在 Word 中逐项核对数据、公式、引用、修订及分页。
>
> 示例规则未经学校或期刊官方背书。工具无法认定学术诚信、研究方法正确性或投稿合规性，也不保证录用、毕业或通过查重。请依据研究原始记录和实际适用的规范核实每条 AI 建议，由作者决定是否采纳并完成最终审核。
>
> **请保护未发表论文。** 副本可能保留作者身份、历史批注、修订和隐藏内容，报告与规则草稿也可能含原文。请勿将这些材料上传到公开 Issue、日志或代码仓库。外部审阅及 Agent 宿主均可能传输敏感信息，分享前请确认权限和接收方。详见[隐私与安全说明](SECURITY.md)和 [MIT 许可证中的无担保条款](LICENSE)。

## 安装

在解压后的项目根目录运行。项目声明要求 Python 3.11 及以上。先创建虚拟环境，按系统选择一条激活命令，再执行安装。若 PowerShell 限制脚本执行，可直接调用 `.venv\Scripts\python.exe` 和同目录中的可执行文件。

```bash
python -m venv .venv
```

Windows PowerShell

```powershell
.\.venv\Scripts\Activate.ps1
```

macOS / Linux

```bash
source .venv/bin/activate
```

```bash
python -m pip install .
paperlint --help
```

## Quick Start

在[安装](#安装)完成后，从项目根目录打开终端。先看计划，这一步不会写入 Word 文件。

```bash
cd examples/submission
paperlint format draft.docx --rules journal.yaml --dry-run
paperlint format draft.docx --rules conference.yaml --dry-run
```

这次实测，期刊版列出 23 项修改，会议版列出 28 项。它们是属性修改数，不代表论文有这么多错误。确认计划后分别导出副本。

```bash
paperlint format draft.docx --rules journal.yaml --output my-journal.docx
paperlint format draft.docx --rules conference.yaml --output my-conference.docx
paperlint validate draft.docx my-journal.docx --policy format
paperlint validate draft.docx my-conference.docx --policy format
cd ../..
```

**怎么判断排对了？** 在 Word 中打开两份副本，对照第一节的行距和表题位置。再看表 1 第一行，West gate 的两个数值应仍为 27.2 和 35.6。最后检查验证报告中的意外变化和未执行项。

**换成自己的投稿指南。** 复制一份 YAML。假如指南只要求正文 12 磅、1.5 倍行距，就只保留下面的规则。这里的正文默认指使用 Normal 样式的普通段落。遇到固定值 18 磅行距，不要写成 1.5 倍，请在 Word 中单独核对。

```yaml
body:
  font_size_pt: 12
  line_spacing: 1.5
```

### 另试一份带批注的例稿

从干净的项目副本开始。生成器和 DOCX 输出都拒绝覆盖已有文件，重复操作时请换用新文件名。

```bash
python examples/create_sample.py
paperlint inspect examples/sample.docx
paperlint rules validate rules/university.example.yaml
paperlint check examples/sample.docx --rules rules/university.example.yaml --format terminal
paperlint format examples/sample.docx --rules rules/university.example.yaml --dry-run
```

示例故意包含格式问题。check 查出问题会返回 1，包含需要人工复核的提示。执行异常请查看错误输出。默认报告为 JSON，也可指定 `--format markdown`。先查看修改计划和跳过的位置。

## 自动排版

确认计划后再执行下面的命令。程序在新文件中局部调整属性，输出前检查完整性。验证失败会返回非零退出码。交付前请查看意外变化和未执行的检查。

```bash
paperlint format examples/sample.docx --rules rules/university.example.yaml --output formatted.docx
paperlint validate examples/sample.docx formatted.docx --policy format
paperlint diff examples/sample.docx formatted.docx --policy format --format html --report changes.html
paperlint format formatted.docx --rules rules/university.example.yaml --dry-run
```

## Word 原生批注

```bash
paperlint review formatted.docx --profile academic --output reviewed.docx
paperlint validate formatted.docx reviewed.docx --policy review
```

离线示例将提示核对“three replicates”的重复类型。在 Word 审阅窗格检查选区。review 核对段落 ID、Unicode 字符偏移和原文，跳过重叠范围并报告未定位建议。旧版 annotate 命令添加整段批注。

## YAML 规则

可将以下示例保存为 lab.yaml，替换上文的规则路径。示例无学校或期刊官方背书。指定规则文件时，未填写的正文及页面属性保留原样。省略规则文件会启用内置默认值。字号按磅、行距按倍数、页边距按厘米填写。

```yaml
name: Lab example
body:
  font_name: Times New Roman
  east_asia_font: 宋体
  font_size_pt: 12
  line_spacing: 1.5
headings:
  1:
    alignment: center
page:
  left_cm: 3
```

```bash
paperlint rules build examples/guideline.example.md --output draft.yaml
paperlint rules explain draft.yaml
paperlint rules confirm --help
```

Rule Builder 从 DOCX、有文本层的 PDF、TXT 和 Markdown 提取明确要求。检查出处、解决冲突并逐条确认后才能使用生成的规则包。扫描页需另行转录或 OCR。

## Skill 与 MCP

```bash
python -m pip install ".[mcp]"
paperlint-mcp --help
paperlint-mcp-approve --help
```

复制 [Skill 文件夹](skills/paperlint) 到宿主的技能目录并重新加载。按 [配置示例](examples/mcp-config.example.json) 填写程序、专用工作区、独立私有审批目录的绝对路径。工具调用只使用相对路径。用户应在可信终端核对并批准对应操作。禁止 Agent 接触审批目录或代为操作审批终端。详见[安装及审批流程](docs/agent-integration.md)。

## 隐私与安全

报告和规则草稿可能含原文，请按论文相同级别保管。MCP 限制路径、ZIP 解压和 XML 解析。CLI 使用当前用户的文件权限。不可信文件应隔离处理。MCP 的结构信息可能进入宿主模型，释放原文需单独授权。

外部审阅会发送段落文本、提取的表格数据和题注。仅在有权传输时使用可信端点。通过环境变量 PAPERLINT_API_KEY、PAPERLINT_MODEL 和可选的 PAPERLINT_API_BASE 配置。CLI 要同时指定 `--provider openai-compatible` 和 `--enable-external`。MCP 还需服务端启用和本地批准。所有建议都需要人工判断。

## 已知限制与路线图

复杂域、修订、浮动对象及多层继承版式可能被跳过或误判。字体替换与实际分页需要人工检查。结构验证无法证明 Word 渲染一致或研究结论正确。后续优先验证 Word 打开与另存、补充真实文档样本、加强隔离，并开发 GUI。

开发环境运行 `python -m pip install -e ".[dev,mcp]"`，再运行 `python -m pytest -q`。

[Formatting](docs/formatting.md) · [Rule Builder](docs/rule-builder.md) · [Review](docs/review.md) · [Integrity](docs/integrity.md) · [Release audit](docs/release-audit.md) · [MIT](LICENSE)

## 核心功能与状态

| 状态 | 范围 |
| --- | --- |
| 已实现 implemented | DOCX 解析、部分继承样式检查、排版计划、支持范围内的 Word 原生批注、OOXML 差异报告、CLI 和十个 stdio MCP 工具。 |
| 实验性 experimental | 段落角色和编号推断，标点、单位、缩写及引用候选，规范提取，离线和可选模型审阅。 |
| 已规划 planned | 图形化修改审阅、扩大经授权的真实文档回归样本库。 |
| 未验证 unverified | Word 桌面排版、Zotero 刷新、真实模型输出、第三方 Agent 宿主以及完整系统和 Python 版本矩阵。 |
