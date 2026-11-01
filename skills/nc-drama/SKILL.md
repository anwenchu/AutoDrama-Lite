---
name: nc-drama
description: 调度 AutoDrama-Lite 多环节短剧制作，查看项目进度、选择下一步、管理付费预算和任务恢复；单独编剧、美术、导演、审查、配音剪辑使用对应专业技能。
---

# 短剧制作总控

只负责流程、进度、交接和执行调度。专业工作交给对应skill，不在总入口复制全部创作规范。先读 [共享运行与阶段交接](references/runtime.md)。

## 专业分工

| 需求 | 技能 | 主要产物 |
|---|---|---|
| 故事、人物动机、剧本与旁白 | $nc-drama-script | script.md、人物表 |
| 定妆、场景、道具、首帧 | $nc-drama-art | assets.json、批准图片 |
| 调度、分镜、运镜、视频提示词 | $nc-drama-director | shots.json |
| 语义/素材/成片审查 | $nc-drama-review | findings、reviews.json |
| 配音、时间戳、字幕、声音、剪辑 | $nc-drama-post | 音频与导出 |

这些都是同一会话可独立调用的专业skills，不强制多Agent。Grok请求、下载和FFmpeg属于共享执行工具，不为每个API再建一个skill。

## 每次执行

1. 确认 PROJECT，运行共享 scripts/status.py，向用户展示“环节 / 产物 / 审查状态 / 阻塞 / 下一步”。已有有效成果不重做。
2. 根据请求和实际依赖读取对应专业 SKILL.md。只做用户授权范围：仅编剧不调用付费出图，仅看进度不改变项目。
3. 阶段产物完成后运行结构检查，由专业审查记录具体证据。上游变更导致审查过期时只回到受影响阶段，不伪造完成度。
4. 生成前检查结构化预算与有效审查，逐镜调用 video.py plan/submit/poll/download。submit前报价预留；--retake 明确表示新生成。阶段结束重新显示进度。
5. 提交结果不明先核查供应商；`video.py recover PROJECT SHOT --take ID --remote-id 已核实ID --note 证据`，再poll。401/400/429等明确拒绝修正后可显式重试；超时/5xx不盲目重提。图片结果不明先核查，不能删除记录重试。
6. 支持任意候选选择：视频 approve/poll/download 可 --take，图片 approve/download 可 --candidate；不默认最新就是最好。
7. 完成所有镜头后交后期合成和全片审查。预演、导出、正式验收是不同状态；输出文件存在不代表成片质量通过。

未配置 API 时先跑免费编剧、分镜、配音与预演，明确哪些美术/视频仍未完成。XAI_API_KEY 只读环境，.env不自动加载，不在聊天或项目文件写密钥。
