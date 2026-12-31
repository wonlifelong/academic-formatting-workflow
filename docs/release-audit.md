# PaperLint 0.1.0 发布前审计

**建议限于本地、受控的预发布试用。** 使用副本，保留原稿。任何正式提交都应在目标版本的 Word 中逐页复核。当前 Git 仓库没有 HEAD，下列文件清单来自本轮编辑记录与文件时间，无法给出相对既有提交的差异。没有推送代码或发布包。

## 实测证据

- Windows，Python 3.14.7，pytest 9.2.0。最终 [pytest 输出](audit-pytest.txt) 为 99 passed in 45.53s。包含 18 个新增参数化测试实例，原有 81 项也在本次运行中。运行时间只描述本次测试。
- coverage.py 7.18.1 合并主进程和 MCP 子进程的两份数据。[覆盖率明细](audit-coverage.txt) 的 83% 为语句和分支综合值，3499 条语句中 482 条未执行。用例数量和覆盖率均无法证明不存在损坏风险。
- Ruff 0.17.8 的 ruff check 以及 python -m compileall -q src tests examples 通过。Typer 参数构造声明为不可变调用。针对同步循环内的局部函数、PDF 逐页失败和 MCP 最外层错误脱敏保留了局部 lint 豁免。
- 全新 venv 从本地源码非编辑安装 .[mcp]，pip check 无依赖冲突。最终版本又在该环境重新打包安装，使用新建临时目录中的示例副本和实际控制台程序，未依赖源码导入路径。未测试从 PyPI 安装。
- 生成示例、inspect、规则 validate 成功。check 返回 1，符合样例存在问题的预期。dry-run 的 22 项与实写计划逐项相同，原件字节相同，format 策略验证及 HTML 报告成功，再次预览 0 项。review 离线生成 1 条批注，python-docx 重新打开计数一致，review 策略验证通过。规则 build 和 explain 成功。
- 官方 SDK 实际启动 stdio 服务并调用十个工具，测试覆盖拒绝、授权、预览、写入及比较。审批交互由测试替身完成。两个 MCP 控制台入口的 --help 正常。Skill 通过 quick_validate.py 结构检查，未安装到第三方宿主或验证其自主调用行为。
- 未向真实模型发送论文。外部适配器为 Mock 测试。未执行 GitHub Actions 矩阵、完整 XSD、Word 渲染、真实审稿效果、性能或渗透测试。

## 审计发现与处理

| 风险 | 发现 | 修复和证据 |
| --- | --- | --- |
| 高 | 只配置标题的文件也可能触发正文与页边距修改 | 文件仅应用显式属性，保留不传文件时的默认值。YAML 和 JSON 回归断言只改标题。已有用户如依赖隐式默认值，应在升级前补写属性并重新预览。 |
| 高 | Zotero 等跨段域中间缺少本地标记，可能被排版或加批注 | 按正文块跟踪域嵌套深度。合成三段书目域验证中间段跳过并报告未定位。旧 annotate 对复杂段和已有范围也保守跳过。 |
| 高 | 旧式统一边距可能使窄页面没有可打印区域 | 与嵌套规则共用页面宽高检查，尺寸或边距结构缺失时跳过。未模拟装订线、镜像页或打印机。 |
| 中 | 字符缩进误当作 0 磅，自动间距 on 未识别 | 无可靠换算时保留原值并跳过。未实现全部字体回退和列表样式级联。 |
| 中 | “表明”被误识别为题注，汉字后数字单位漏报 | 无样式题注候选要求编号，改进单位边界，保留人工复核。 |
| 中 | 模型可传入布尔偏移或字符串数字，定位失败的虚构引文会进入报告 | 严格类型校验，拒绝回显无效原文和 ID，处理异常响应、非法密钥字符，关闭 CLI 异常局部变量展示。重复文本、表情及跨 Run 测试核对第二个选区。无法排除模型选对原文却判断错误。 |
| 中 | 重复 JSON 键、等价标题键和无限值可能绕过规则意图 | 加载时拒绝重复、混合范围、无效键和非有限数。规范解析仍需人工核对例外和冲突。 |
| 低 | 原文档遗漏激活步骤且示例无法展示离线审阅结果 | 双语指南补齐激活、退出码、确认边界及功能状态。示例加入可定位的重复类型表述。 |

## 剩余风险与发布条件

1. 现有测试以合成 OOXML 和故障注入为主，可核对 XML、关系、媒体和原文。实际字体、分页、域刷新、修订交互和 Word 修复提示需在多版本 Word 中打开、另存、刷新并复查。签名、嵌套内容、复杂排版应交人工处理。
2. CLI 无 MCP 工作区隔离。仅在专用目录中处理可信文件。限制工作区权限并隔离审批终端，避免同账户进程并发替换文件。独占新建避免覆盖，但磁盘写入途中中断仍可能留下不完整文件。结构通过后仍要核对发布文件。恶意 PDF 解析资源耗尽、并发路径竞争未完成独立验证。
3. MCP 默认脱敏仍有文件名、结构和格式元数据。未验证真实端点留存策略、第三方宿主日志或宿主能否严格隔离审批。未经许可禁用外传。文本定位和固定建议目录无法证明科研判断或抵御所有提示注入。
4. 旧 semantic.py 协议覆盖率 0%，document.py 18%，rules.py 60%，mcp_safety.py 70%。旧接口不应作为发布安全门。优先补齐平台特有文件句柄、审批终端、异常清理、真实模板与跨平台安装测试。完成上述验证前不建议宣称稳定兼容或无人值守安全。

## 变更文件清单

- 根目录与示例：README.md、README.zh-CN.md、pyproject.toml、examples/create_sample.py。
- 文档：docs/formatting.md、docs/release-audit.md、docs/audit-coverage.txt、docs/audit-pytest.txt。
- src/paperlint/ 功能或校验调整：cli.py、formatting.py、models.py、parser.py、review.py、review_adapters.py、review_models.py、rules.py、rules_cli.py、styles.py、workflow.py、yaml_rules.py。
- src/paperlint/ 静态清理、局部重构及导入调整：diff_report.py、document.py、field_inventory.py、guideline_extract.py、guideline_parse.py、integrity.py、integrity_snapshot.py、mcp_approval.py、mcp_safety.py、mcp_server.py、mcp_service.py、package_validation.py、review_integrity.py、rule_builder.py、semantic.py。
- tests/：新增 test_release_audit.py；调整 test_review.py、test_formatting_yaml.py、test_mcp.py、test_workflow.py、test_integrity.py、test_package_regression.py、test_parser_lint.py、test_rule_builder.py、ooxml_fixture.py。其中部分仅做静态清理。

## 复现

安装开发依赖后运行以下命令。覆盖率采集须启用子进程补丁，否则 stdio 服务的代码会被漏计。

~~~bash
python -m pip install -e ".[dev,mcp]"
python -m pip install coverage==7.18.1 ruff==0.17.8
ruff check
python -m compileall -q src tests examples
python -m coverage run --rcfile=coverage.ini -m pytest -q --tb=short
python -m coverage combine
python -m coverage report
~~~

coverage.ini 内容如下。

~~~ini
[run]
branch = True
source = paperlint
patch = subprocess
parallel = True
~~~
