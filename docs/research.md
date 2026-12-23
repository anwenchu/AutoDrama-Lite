# 来源与取舍

研究日期：2026-11-02。浏览在线文件，未固定到 commit；这些上游内容未来可能变化。本仓库独立实现，无复制上游源代码或整篇规则文件。

| 来源 | 借鉴 | 简化与改变 |
|---|---|---|
| [shuohao 分镜 skill](https://github.com/eternityspring/shuohao-skills/blob/main/skills/novel-storyboard/SKILL.md) | 剧本与拍法分离、节拍引用、确定性校验 | 一个入口，五步流程；不照搬固定镜长、多层内容系统和大量关卡 |
| [火宝 generation.ts](https://github.com/chatfire-AI/huobao-drama/blob/master/backend/src/services/generation.ts) | 生成、查询、下载分离，保存任务以恢复 | 用本地 JSON 代替数据库和服务端；提交歧义先核查、不盲目重提 |
| [火宝 adapters/types.ts](https://github.com/chatfire-AI/huobao-drama/blob/master/backend/src/services/adapters/types.ts) | 请求/响应适配边界 | 先提供一个有限的 JSON 接口桥接，特殊协议按需增加 |
| [火宝 ffmpeg-merge.ts](https://github.com/chatfire-AI/huobao-drama/blob/master/backend/src/services/ffmpeg-merge.ts) | 本地媒体合成 | 正式导出不跳过缺镜，预览明确占位 |
| [PRINTFILM 分集规则](https://github.com/yi1108/printfilm/blob/main/docs/EPISODE_RULES.md) | 画面/对白/旁白区分、来源变化检测、单镜重做 | 不强制片头；以当前模型能力设时长；文档中的未来规划不视为已实现 |

上游许可标注：shuohao Apache-2.0，PRINTFILM MIT；火宝 README 当前标注 CC BY-NC-SA 4.0，研究机制但未复用其代码。此处不是法律结论；后续实际复制任何上游文件时应核对该文件和固定版本的许可并保留所需声明。

## 本次具体接入依据

- [Grok 视频生成](https://docs.x.ai/developers/model-capabilities/video/generation)：request_id 异步轮询、生成时长、generate_audio。
- [Grok 图生视频](https://docs.x.ai/developers/model-capabilities/video/image-to-video)：image.url 支持 data URI，因此本地首帧无需上传公共图床。
- [Grok 图片生成](https://docs.x.ai/developers/model-capabilities/images/generation)、[单图编辑](https://docs.x.ai/developers/model-capabilities/images/editing)、[多图编辑](https://docs.x.ai/developers/model-capabilities/images/multi-image-editing)：定妆、场景及基于已选参考的镜头首帧。
- [EdgeTTS](https://github.com/rany2/edge-tts)：在线配音与 WordBoundary 时间戳；不用 Whisper 重复识别已知 TTS 台词。
- [pysubs2](https://pysubs2.readthedocs.io/en/latest/)：制作 SRT/ASS 与样式，实际烧录由 FFmpeg/libass 执行。

模型和服务能力会变化；默认视频采用官方文档推荐用于简单镜头的 grok-imagine-video-1.5-lite，角色、场景和首帧改用会话内置 GPT Image；Grok 图片接口文档仅保留为历史接口资料（仅用于理解和恢复旧任务，不支持提交新图片）。未固化服务价格或声称绝对低成本，成本须结合当时价格及可用素材比例判断。

## 2026-11-03 创作质量补充

本次读取了[Drama Skills编剧原始规则](https://github.com/zenstory-ai/drama-skills/blob/main/skills/short-drama-write/SKILL.md)：借鉴场景状态变化、对白行动意图、能演不解释、声音参与叙事的方向；独立设计creative.json、按版本证据门槛与提示词编译，不复制其源文件。也读取了[ai-film-director编剧提示词](https://github.com/BitraAI/ai-film-director/blob/main/.opencode/agents/screenplay-agent.md)，其字段式交接提醒我们：action/dialogue/visual_intent/audio_intent齐全不等于剧作合格，因此不以字段完整宣称电影质量。该项目不作为“热门”或成片质量证据。

以上为当日在线阅读，未固定commit，不是许可审计或生产效果背书。新增enterprise-v1仅为可执行创作门槛；没有真实项目样本就不宣称极高成片率。后续上游模板要先核实固定版本与许可，再进行有样本的对照评估。
