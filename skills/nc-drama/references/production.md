# 制作约定、代表性样片与逐批验收

> 已显式启用 `project.auto_flow` 的项目遵循 [自动制作模式](automatic-mode.md)，普通新定稿由本机领取。看板项目无需旧版样片和批次表，每次付费重拍必须单独确认具体镜头及报价。下文样片与逐批授权仅适用于独立项目。

适用于付费视频制作、样片、视频选片和交付；仅写剧本/看进度无需配置付费授权。共享执行器为 `scripts/workflow.py`。所有命令中的 PROJECT 为当前项目，BASE 为真实 nc-drama 目录。不要把命令示例当作用户授权，不伪造用户原话或检查结果。

## 制作顺序与停止条件

1. 先用简短中文剧情和人物现场交互确认创作方向。制作约定写清作品形式、市场、承诺、冲突/选择/后果、必须出现和禁止出现的内容、实际视听检查能力。硬性要求不能因模型困难而静默删掉。用户改变市场/对白等是正常迭代，执行器负责同步。
2. 编剧写戏，导演负责将关键选择与反馈拍出来。去掉解释卡后仍应能理解关键行动；图卡可补年月/产品读数，不能替代人物冲突、关系变化和结局兑现。
3. 配置 `production-plan.json`，用 `workflow.py configure PROJECT --file /absolute/production-plan.json` 校验并存入 workflow.json；不配置/约定过期时禁止新付费提交。旧项目必须显式接入，不能因旧 preflight pass 自动跳过。
4. 制作一个小的、代表最终风格的连续样片，60秒项目可优先考虑约12—15秒，按真实需求选长度，不强制所有项目相同时长。多镜项目至少相邻两镜；包含人物对白与反应、关键设备/产品操作和最终采用的声音/图形方式。不能把全片标成样片绕过门槛。
5. 样片实际拼接并完整看听通过后，只在这里请用户确认一次作品风格；技术错误先由执行者检查，不能要求用户反复逐镜代劳。已有明确针对该样片的确认直接记录，不重复询问。没有声音/动态检查能力，必须早说并安排这次真实播放核验，不能靠ASR或静帧填pass。
6. 后续每批首次生成1—3镜。上一批有效选片完成、已可连接的相邻镜头实际拼接检查通过，才开下一批；后续按已确认风格自动执行，不增加逐镜用户审批。已有任务先恢复/比较；不自动重拍。
7. 全片正式导出前检查所有相邻切点；正式导出后还需完整作品视听/叙事验收。时长、尺寸、音轨和文件存在是技术检查，不是成片通过。失败样片/重大素材问题会hold，停止新增付费请求；解除hold仅记录用户实际继续依据，不赠送任何生成授权。

## 计划数据

```json
{
  "brief": {
    "format": "人物现场对白短剧，无旁白",
    "audience": "英国观众",
    "promise": "重生后通过一次关键选择改变自己和母亲处境",
    "dramatic_engine": "母亲质疑、主角选择、交易结果、关系与生活变化",
    "review_route": "实际播放视频及音轨；当前工具不能听时，由用户一次样片播放核验",
    "product_operation": true,
    "must_have": ["Toobit页面在可用设备显示面内", "母子现场问答与反应"],
    "forbidden": ["旁白", "把关键表演换成大面积黑底说明卡", "自动重拍"]
  },
  "pilot_shots": ["S001", "S002"],
  "pilot_reason": "覆盖母子表演、实际设备操作以及相邻切点",
  "batch_size": 2,
  "batches": [["S003", "S004"]],
  "handoffs": [
    {"from":"S001","to":"S002","type":"continuous","time_space":"同一厨房同一时刻","character_eyeline":"母亲画右儿子画左，视线相接","action_props":"上一镜右手离开笔记，下一镜才接近触控板","visual_bridge":"同一桌面/窗户与笔记位置","sound_bridge":"保留完整问答，不截音节；本例硬切","orientation_cue":"共享厨房地理"},
    {"from":"S002","to":"S003","type":"time_jump","time_space":"翌晨同一厨房","character_eyeline":"维持人物关系，允许日夜变化","action_props":"操作完成后切反应，不重复点击","visual_bridge":"相同窗框、服装有来源","sound_bridge":"上一句完整结束，给下一句反应留白","orientation_cue":"晨光与已实现的时间提示共同建立新时点"},
    {"from":"S003","to":"S004","type":"continuous","time_space":"同一场景同一时刻","character_eyeline":"保持轴线与对话对象","action_props":"交接前手空，交接后物品有归属","visual_bridge":"上一镜视线引导下一镜揭示","sound_bridge":"保留对方回应，不用新旁白解释","orientation_cue":"同场反打"}
  ]
}
```

镜号、故事和handoffs必须改成真实项目。`handoffs`按整片顺序覆盖每对相邻镜头；详见[连续性](continuity.md)。`graphics_limits`可选：`max_fullscreen_fraction`、`max_large_panel_fraction`为本项目明确采用的0—1比例；统计按单个不透明图层达到全屏或45%画面的时段取并集，不能检测所有小图层拼合的遮挡。未设时只统计，不套用某次事故的比例当行业标准。所有大面积图卡变更都会使受影响样片/拼接验收失效，即使没设数值限制也须重新看成片。

配置会绑定需求、剧本、作品形式和供应商版本。镜头生成输入变化使该镜范围授权失效；修改计划保留旧记录但使旧样片/授权过期。图形、入出点、音轨、输出设置或媒体变化，会使相关拼接证据过期。总预算/费用说明变化不应伪造新视听检查。

## 范围授权与费用

总预算仍由budget.py控制；此外每次请求必须匹配一次性镜头范围授权：

```text
python BASE/scripts/workflow.py authorize PROJECT --shots S001 S002 --max-cost 0.30 --evidence "用户已授权的样片制作范围原话/可定位依据"
python BASE/scripts/video.py submit PROJECT S001
```

一份首次授权可以覆盖用户已同意的整批/全片首次范围，样片门槛仍单独拦截扩量，无需每批重新向用户请款。每镜在一次授权中只能消费一次，调用API前即消费；超时、拒绝、失败均不自动还回权限/退款。授权费上限与总预算同时生效。`--grant ID`可显式指定。

只有用户明确授权该镜新一次生成时才记录重拍：

```text
python BASE/scripts/workflow.py authorize PROJECT --kind retake --shots S002 --base-take 已有候选ID --max-cost 0.15 --evidence "用户针对这一次S002新生成的明确指示"
python BASE/scripts/video.py submit PROJECT S002 --retake --grant 授权ID
```

该授权绑定镜头输入、已有任务集合及单次上限，不能用于连续重拍。镜号/模型/提示词重命名不能绕过限制。不得把预算余额、“继续”、review通过或本文件当作重拍同意。

## 实际样片与检查证据

```text
python BASE/scripts/workflow.py assemble PROJECT --kind pilot --shots S001 S002 --takes 已明确选出的候选1 候选2
python BASE/scripts/workflow.py inspect PROJECT --file drafts/pilot-check.json
python BASE/scripts/workflow.py confirm PROJECT --cut 样片ID --evidence "用户实际观看该样片后确认风格的原话/依据"
```

assemble使用现有视频，实际渲染graphics与音轨并拼接；不调用生成API。必须明确候选，不默认最新最好。只输出有效实际镜段，不把其他镜头占位剪进样片。native字幕转录仍需独立落实，不能暗示该命令自动完成原生字幕/口型修复。

检查JSON格式如下。示例的待检查不能用于pass，只有真实检查过才填写证据：

```json
{
  "kind":"pilot", "cut":"实际assemble返回的ID",
  "media":"outputs/pilot-实际ID.mp4", "verdict":"fail", "reviewer":"codex",
  "note":"待完成实际声音与动态检查，不能批准",
  "checks": {
    "full_motion":{"status":"uninspected","evidence":"尚未完整播放"},
    "identity_anatomy":{"status":"uninspected","evidence":"尚未核对身份、服装、手臂/拇指归属"},
    "continuity":{"status":"uninspected","evidence":"尚未连看切点"},
    "performance":{"status":"uninspected","evidence":"尚未检查说话人/听者反应"},
    "audio":{"status":"uninspected","evidence":"只有转录文本，没有实际听过"},
    "dialogue_lips":{"status":"uninspected","evidence":"尚未检查对白及口型"},
    "story":{"status":"uninspected","evidence":"尚未确认可理解的冲突/选择/变化"},
    "style":{"status":"uninspected","evidence":"尚未确认是约定的短剧形态"},
    "graphics":{"status":"uninspected","evidence":"尚未检查是否遮挡关键表演"},
    "product_operation":{"status":"uninspected","evidence":"尚未核对设备/动作/反馈"}
  }, "findings":[]
}
```

逐镜记录用 `kind=take`、`take=候选ID` 和 `media=该候选实际文件`。核对完整运动、身份与形体、连续性及实际声音。有人物时检查 performance，画内发言时检查 dialogue_lips。无台词镜仍要听有无多余语音，同场画外音要听声源和串声。产品操作镜号在 brief.product_shots 列出，涉及这些镜头的审查须包含 product_operation。旧计划只有 product_operation=true 而无镜号时保守保留该项。无适用项可省略，范围不明时保留待检查。必须先通过实际检查才可选片。

切点检查用`assemble --kind sequence --shots 相邻镜号... --takes 对应候选...`，记录`kind=sequence`与实际cut。可以一个连续序列覆盖多个相邻切点，减少重复工作；无需每对单独写报告。所有镜头单独通过也不能代替连看。

正式导出仍由edit.py完成（qc pending）。最终inspect使用`kind=final`、最新正式MP4路径和完整实际检查证据，再`review.py post --verdict pass ...`；正式导出文件必须当前有效。用户否定的导出不能由旧note重新标pass。

## 记录的能力边界

代码能核验状态、费用范围、版本、文件哈希、相邻覆盖和检查项完整性，无法证明人真的看听过，也无法自动评判戏好不好。检查者必须诚实记录uninspected/fail；用户一次样片确认不是伪装的自动审批。生成质量失败先停，优先评估现有素材，不靠更多review轮数、转场特效、遮罩或花钱补拍宣称解决。

## 样片/批次的美术预审范围

先完成当前样片首帧及其真实依赖，不要求为试样片先画完全部镜头。逐图批准和绑定后，可以记录明确镜号范围：

```text
python BASE/scripts/review.py PROJECT art --shots S006 S007 S008 --verdict pass --note "实际看过的三个首帧及其角色/空间/设备依赖和起止态证据"
python BASE/scripts/review.py PROJECT preflight --shots S006 S007 S008 --verdict pass --note "当前剧本/导演有效，样片范围美术、结构和请求规格已检查；动态与声音未验收"
```

范围记录写入scoped_stages，不把全片art/preflight写成pass。尚未完成的其他镜头继续显示未通过，不能借样片记录提交未覆盖镜头。视频submit/import和实际assemble按覆盖的镜号检查；全片正式导出仍要求完整全片预审。更换该范围首帧、其角色/场景/设备依赖或导演/剧本会使对应记录过期。范围通过不改变budget、hold、风格确认或重拍授权。

## 创作质量前置

新项目在上述媒体门槛前执行[专业创作契约](creative-quality.md)：剧本吸引力、人物表演、对白与声音需要当前版本的具体证据，不能用空findings和通用备注拿到pass。旧项目升级保留原素材及历史，不自动授权重拍。代表性样片必须验证主要戏剧功能；成片率报告带样本分母和未审查覆盖，未做实际全片验收不计成功。
