# 共享运行与交接

这是同一套件的多个专业技能，不是多个后台服务。默认当前Codex串行切换专业职责，不自动启动多Agent。每个技能只读所需规则，只修改自己的产物；需要上游变更时明确退回，不能静默改别人阶段。

1. 先解析当前 SKILL.md 的真实路径（跟随软链接）。其父级 skills 下的 nc-drama 是共享核心；仓库根为 skills 的父级。优先复用仓库 .venv/bin/python 和同目录 ffmpeg/ffprobe，仅为本次命令设置 FFMPEG_BIN/FFPROBE_BIN。
2. PROJECT 必须是用户当前项目或指定目录，不能因全局链接而默认写回技能仓库。多项目不明确时先列出候选；不要扫描整个主目录。
3. 开始、阶段结束、恢复或用户问进度时运行 `status.py PROJECT`。直接向用户显示阶段表、有效产物数量、审查过期情况、阻塞原因和下一步，不靠聊天记忆估百分比。`--json` 供工具消费，`--write` 可保存 progress.md 快照。
4. 新项目由 check.py init 创建。新项目 review_policy=staged，生成前要有 script/art/director/preflight 的当前版本审查；旧项目需明确迁移，不把旧汇总 pass 宣称成分阶段通过。
5. 实际检查后执行 `review.py PROJECT STAGE --verdict pass|fail --note '具体证据' [--findings findings.json]`；STAGE=script/art/director/preflight/post。记录绑定输入版本并保留history。程序只能校验记录和版本，不能证明审查者确实看听过，不能虚构证据。
6. 付费前要有用户明确授权，将其落实为结构化 budget：`budget.py configure PROJECT --limit 3 --authorize`。此命令只落授权配置，本身不生成素材。文字 budget_note 不是执行策略；未授权/零预算/未知报价自动阻止提交。配置变化后重做预审。
7. charges.json 对每次生成先预留费用，重试也占预算；结果不明不退款。核实服务账单后可 `budget.py settle ... --request ID --actual 金额 --evidence '账单证据'`。本地仅控制按已核实报价的请求预算，不保证供应商实际账单或税费；价格快照过期时停止付费并核实。
8. 对未知/特殊模型必须配置已核实价格，不猜费用。导入、配音、进度查询、字幕和本地剪辑不产生Grok生成费用。恢复远端任务及下载不重新生成。
