# PaperLint

[English](README.md)

像检查代码一样检查学术论文。PaperLint 从 DOCX 中提取结构、列出格式问题、预览修改并比较处理前后的内容。语义审阅单独运行，安装完成后默认离线使用。

## 核心功能与状态

| 状态 | 范围 |
| --- | --- |
| 已实现 implemented | DOCX 解析、部分继承样式检查、排版计划、支持范围内的 Word 原生批注、OOXML 差异报告、CLI 和十个 stdio MCP 工具。 |
| 实验性 experimental | 段落角色和编号推断，标点、单位、缩写及引用候选，规范提取，离线和可选模型审阅。 |
| 已规划 planned | 图形化修改审阅、扩大经授权的真实文档回归样本库。 |
| 未验证 unverified | Word 桌面排版、Zotero 刷新、真实模型输出、第三方 Agent 宿主以及完整系统和 Python 版本矩阵。 |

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
