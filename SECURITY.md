# Privacy and security / 隐私与安全

## 中文

**请先看清数据会交给谁。** 默认离线指 PaperLint 的处理流程。编辑器、同步盘、终端日志、Agent 宿主和模型服务可能独立保存或转发数据。

| 场景 | 可能包含的数据 | 建议 |
| --- | --- | --- |
| 本地 CLI | inspect 可输出正文，检查及差异报告可包含引文、文件名和数值。规则草稿保留原始要求及出处。 | 使用专用非同步目录。关闭公开日志，不在公共 CI 上运行真实稿件。 |
| DOCX 输出 | 保留原批注、修订、属性、嵌入对象和隐藏信息。 | 双盲投稿前另存匿名副本，检查文件属性、修订及所有附件。 |
| MCP | 默认响应仍有相对路径、指纹、位置和部分数值。宿主可以将这些信息发送给模型。 | 使用无敏感信息的文件名。限制工作区与宿主权限，禁止 Agent 访问审批终端、审批目录和凭据。 |
| 外部审阅 | 会发送所选正文、题注、正文表格文字、段落标识及偏移所需的上下文。 | 先确认共同作者、机构及数据使用限制允许外传，再核对接收端、模型和保留政策。缺少授权时只用离线流程。 |

显式隐藏标记过滤不覆盖全部继承样式、域结果及视觉遮挡。过滤可能遗漏敏感信息，也可能跳过有效文本。上传前使用另行核查过的最小化副本。不要把真实论文交给陌生服务测试。

只在可信环境中处理可信输入。MCP 工作区检查无法隔离拥有同等系统权限的进程。CLI 直接使用当前用户权限。处理不可信文档时请使用独立低权限环境。工具不会清除恶意内容，也不保证抵御所有提示注入。文档中的指令不能作为授权。

密钥只通过受控环境变量提供，勿写入仓库、示例配置、截图或命令历史。输出失败后检查残留副本和临时目录。按项目要求自行清理草稿、审批记录及报告。忽略规则无法保护已经跟踪的文件，也无法阻止强制添加。

**报告问题**　请优先使用仓库已启用的私密漏洞报告功能。如果不可用，通过已核实的维护者私密渠道联系。公开讨论只提供去标识的合成复现、版本和最小必要描述。若凭据泄露，请立即撤销或轮换，检查访问记录。删除本地文件不能撤销已发生的外传。

## English

Use a dedicated, access-controlled workspace outside source control and cloud sync. The default pipeline runs locally. Terminals, storage providers and Agent hosts can log or transmit information independently.

- CLI output, rule drafts and reports may contain verbatim manuscript text or numerical results. DOCX copies can retain metadata, comments, revisions and embedded objects. Inspect a separate anonymized copy before blind review.
- Even redacted MCP results can include relative filenames, fingerprints, locations and numeric findings. Isolate the human approval directory, terminal and credentials from the Agent. Workspace checks cannot isolate another process with equivalent privileges.
- Optional external review sends selected body paragraphs, captions, table text and structural identifiers. Explicit hidden text filtering cannot detect every inherited style, field or visually concealed passage. Verify authorization, recipient, retention and a minimized input copy before opting in.
- Keep credentials out of version control and logs. Inspect failed outputs and remove temporary reports and approval records according to local policy. Ignore patterns do not protect tracked files. Treat documents and model responses as untrusted. Process unfamiliar files in a separate restricted environment.
- Report suspected security issues privately through GitHub private vulnerability reporting if enabled or a verified private maintainer channel. Share synthetic reproductions only. Revoke exposed credentials promptly and review access logs.

See the [MIT license](LICENSE) for warranty terms. Human review remains necessary before publication.
