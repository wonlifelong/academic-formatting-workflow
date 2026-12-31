# 从期刊名到待确认的排版规则 / From a venue name to a draft

用户可以先给出期刊名，无需发送论文。下面是一次公开指南检索演示。执行真实任务时请重新查阅官网，确认文章类型、阶段和当期政策。

**检索记录**　PLOS ONE，研究论文初投，2026-12-31 查询。[官方 Submission Guidelines](https://journals.plos.org/plosone/s/submission-guidelines)，Style and Format 部分。这里只展示几个条款，不能据此判断整稿合规。官方指南及下列短摘归原作者所有。

| 官网小节 | 核实结果 | PaperLint 的处理方式 |
| --- | --- | --- |
| Layout and spacing | 稿件文字双倍行距 | [短摘第 1 行](plos-one.txt#L1) 可生成 body.line_spacing = 2.0。仅覆盖可识别的普通正文段落，其他段落仍需核对。 |
| Layout and spacing | 不使用多栏 | [短摘第 2 行](plos-one.txt#L2) 保留为禁止性条款。逐节检查 Word 布局，不自动重建栏。 |
| Page and line numbers | 包含页码和连续行号 | 在 Word 中检查页码并将行号设为连续，跨页查看是否重新起算。 |
| Headings | 标题最多三级 | 检查文档大纲，不擅自合并标题。 |
| Font | 标准字体和字号，排除 Symbol | 没有限定唯一字体和字号。不添加 Times New Roman、12 磅或其他默认值。 |

## 复现草稿

从项目根目录运行。只需公开短摘，无需上传稿件。

~~~bash
paperlint rules build examples/venue/plos-one.txt --output plos-one.draft.yaml
paperlint rules validate plos-one.draft.yaml
paperlint rules explain plos-one.draft.yaml
~~~

输出包括一条待确认正文行距和一条无法自动执行的多栏禁令。草稿不能直接用于排版。将本页与草稿放在一起保存，CLI 本身只记录本地摘录、位置和哈希。规则确认时仅接受已核对的项目，拒绝执行的条款仍须保留在人工清单上。参见[规则确认](../../docs/rule-builder.md)和[操作审批](../../docs/agent-integration.md)。

## What the Agent does

The host searches and reads the public [PLOS ONE guide](https://journals.plos.org/plosone/s/submission-guidelines). PaperLint processes the two local sentences from “Layout and spacing” offline. The first yields a draft double-spacing rule for ordinary body paragraphs only. The second stays on the manual checklist alongside page numbers, continuous line numbering, heading depth and font restrictions. Never assume a fixed 12 pt font or apply the separate journal demonstration profile. Recheck the live source before use.

For other venues, save a source index with the official URL, date, article type, submission stage, heading or page, excerpt line numbers, exceptions and outstanding questions. For conferences include the year, track, anonymity requirements and whether the instructions concern the review copy or camera-ready version.
