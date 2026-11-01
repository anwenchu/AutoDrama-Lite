# 分阶段审查与证据

审查对象为指定版本，不以“字段校验通过”代替艺术或语义判断。专业入口 $nc-drama-review；编剧、美术、导演也可记录其阶段实际自审。

阶段：script / art / director / preflight / post。使用 `review.py PROJECT STAGE --verdict pass|fail --note '具体证据' [--findings findings.json]`。不要手工只写一个汇总 pass。程序记录fingerprint和history，修改后显示 stale；preflight通过要求上游三阶段有效且结构检查通过。

问题清单示例：
```json
[{"artifact":"S003","severity":"major","evidence":"上一镜钥匙在右手，首帧却在左手","suggested_fix":"从定妆与上一镜重新派生首帧","status":"open"}]
```

未解决 blocker/major 时不能 pass。warning 可带说明继续。脚本验证证据记录格式与版本，不会自动证明审查者真实看听过；不得虚构检查或用户确认。

生成前：查节拍/台词来源与顺序、人物资产对应、动作和时长可行性、运镜与起止态、空间连续性及模型能力。旁白不能被误当成画内对白。

逐镜：实际看运动、面貌、服装、手、道具和闪烁，实际听声音。只看静帧不能判定动作和音频通过；候选可 --take/--candidate 指定旧版本。

全片：检查故事、完整声音、字幕、人物和动态衔接。只有当前正式导出可记录post通过；preview不可以。剪辑、声音或字幕变化后需重新导出和验收。
