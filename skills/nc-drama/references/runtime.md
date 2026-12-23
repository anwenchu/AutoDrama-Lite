# 共享运行与交接

> 已显式启用 `project.auto_flow` 的项目遵循 [自动制作模式](automatic-mode.md)，其中看板交接与样片确认规则覆盖旧模式要求，预算不授权自动重拍；未启用时本文保持原样。

这是同一套件的多个专业技能，不是多个后台服务。默认当前Codex串行切换专业职责，不自动启动多Agent。每个技能只读所需规则，只修改自己的产物；需要上游变更时明确退回，不能静默改别人阶段。

1. 先解析当前 SKILL.md 的真实路径（跟随软链接）。其父级 skills 下的 nc-drama 是共享核心；仓库根为 skills 的父级。优先复用仓库 .venv/bin/python 和同目录 ffmpeg/ffprobe，仅为本次命令设置 FFMPEG_BIN/FFPROBE_BIN。
2. PROJECT 必须是用户当前项目或指定目录，不能因全局链接而默认写回技能仓库。多项目不明确时先列出候选；不要扫描整个主目录。
3. 看板项目查 `progress PROJECT` 与 `context PROJECT SEGMENT`，完整历史才查 status。独立项目在开始、阶段结束、恢复或用户问进度时运行 `status.py PROJECT`。直接向用户显示阶段表、有效产物数量、审查过期情况、阻塞原因和下一步，不靠聊天记忆估百分比。`--json` 供工具消费，`--write` 可保存 progress.md 快照。
4. 看板项目由本机服务初始化并按分段预审执行。独立项目由 check.py init 创建，默认原生对白；叙事形式与音轨来源按[对白路线](dialogue.md)记录，用户显式旁白选择优先。独立项目 review_policy=staged 时，生成前要有 script/art/director/preflight 的当前版本审查；旧项目需明确迁移，不把旧汇总 pass 宣称成分阶段通过。
5. 实际检查后执行 `review.py PROJECT STAGE --verdict pass|fail --note '具体证据' [--findings findings.json]`；STAGE=script/art/director/preflight/post。记录绑定输入版本并保留history。程序只能校验记录和版本，不能证明审查者确实看听过，不能虚构证据。
6. 旧模式下付费前要有用户明确授权，将其落实为结构化 budget：`budget.py configure PROJECT --limit 3 --authorize`。此命令只落授权配置，本身不生成素材。文字 budget_note 不是执行策略；未授权/零预算/未知报价自动阻止提交。配置变化后重做预审。
7. 旧模式下 charges.json 对每次 Grok 视频生成先预留费用，重试也占预算；结果不明不退款。核实服务账单后可 `budget.py settle ... --request ID --actual 金额 --evidence '账单证据'`。本地仅控制按已核实报价的请求预算，不保证供应商实际账单或税费；价格快照过期时停止付费并核实。
8. 内置 GPT Image 由宿主管理额度，不走 Grok 费用账本；本地不能指定其模型/API/Key。对未知/特殊视频模型必须配置已核实价格，不猜费用。导入、配音、进度查询、字幕和本地剪辑不产生Grok生成费用。恢复远端任务及下载不重新生成。

## 视频生成费用：旧模式默认不重拍

- 每个镜头仅按用户已授权的首次生成范围提交一次。视频已生成但动作、人物、口型、声音、连续性或画质有问题时，不自动重拍，不调用 --retake，不通过改镜号、模型、提示词或新建任务绕过此限制。剧本/分镜的多轮审查与修订只针对文本，不能套用成多轮付费视频生成。
- 优先复用已有候选、恢复已有任务或重新下载，并检查现有素材能否通过裁切、替换可用片段和本地剪辑解决；不得伪造缺失对白、掩盖关键剧情缺失或将未修复素材标为通过。无法修复则保留问题，报告受影响镜头和交付限制。
- API拒绝、任务失败、超时或结果不明也不自动重新提交生成。先核查远端任务及账单；poll/download/recover只能恢复已有任务，不能借恢复创建新生成。
- 总预算授权、剩余预算、一般性的“继续制作/修好/审查到通过”均不授权重拍。只有用户随后明确授权具体镜头的新一次生成，才可在说明问题、重拍方案、预计新增费用并核对原有预算/报价后执行；不得超出该次授权自动追加候选。

## 生产门槛与实际证据（旧模式）

独立项目新付费提交还须执行[制作约定与样片](production.md)：workflow.json计划、具体镜头范围授权、样片确认和逐批实际验收独立于总预算及preflight。相邻镜头须按[连续性](continuity.md)记录并实际拼接，单镜通过不等于能剪。workflow.py inspect保存实际检查；系统只能校验文件/版本和声明完整性，不能证明看听发生过。用户否定或重大检查失败后hold，不自动重拍。

9. 新项目默认creative_policy=enterprise-v1；旧项目无此字段仅表示legacy。工作流升级或新制作阶段按[创作契约](creative-quality.md)显式enable并复审。quality.py 的 enable/assess 只做本地版本与证据管理，不授权生成；metrics只报告当前输入样本。
