---
name: nc-drama
description: 面向个人创作者制作旁白驱动的 AI 剧情短剧，使用角色定妆与场景美术、导演分镜、EdgeTTS 配音时间戳、Grok 图生视频、pysubs2 字幕及 FFmpeg 合成；支持导入首帧、继续任务和局部重拍。不用于影视解说混剪。
---

# nc-drama：旁白驱动的极简短剧

Codex 负责编剧、人物塑造、美术与导演提示词及审查；本地脚本负责可靠执行。`BASE` 是本 skill 所在目录，不是当前工作目录。不另搭平台、数据库或多 Agent 系统。

## 开始与恢复
- 先读项目 project.json、script.md、shots.json、assets.json 和 reviews.json，从未完成处继续。
- 新项目：`python3 BASE/scripts/check.py init PROJECT`。默认 60 秒、9:16、旁白驱动、Grok 视频和图片官方 API；预算备注默认不授权付费，先完成创作。
- 运行需要 Python 3.12+、edge-tts、pysubs2、FFmpeg（含 libass）及 FFprobe。依赖版本见 BASE/requirements.txt；仓库根也有同内容。优先项目虚拟环境，不擅自改系统软件。FFMPEG_BIN/FFPROBE_BIN 可指定路径。
- XAI_API_KEY 从环境读取，不写入数据或日志；.env 不自动加载。API 提交前检查用户已有授权范围和预算，获授权后无需每镜重复确认。仅要求制作 skill 不代表授权付费出图/视频。

## 1. 剧本和人物
读 [writing.md](references/writing.md)。保留 source.md，写 script.md，动作/旁白拍用 B001 等稳定 ID。优先一个主要冲突、少人物、少地点；旁白推动剧情，画面展示行动和反应。角色记录目标、关系、性格、外观和说话方式，不把“漂亮人物”当成人物塑造。

## 2. 定妆、美术与导演分镜
读 [art.md](references/art.md)、[directing.md](references/directing.md)、[data.md](references/data.md)。
- assets.json 列 character/location/prop/frame；先出主要角色定妆与复用场景，再从已选参考派生每镜首帧，按实际需要补近景、侧面、表情和服装变体。统一 project.style。
- `art.py generate/import/approve/bind` 管图片；已有首帧直接 `video.py frame PROJECT S001 IMAGE`。未实际看过图片不能批准；文字描述不能冒充参考图。
- shots.json 一条是可独立生成的短镜段：节拍、画面、起止状态、动作、运镜、narration、图片引用。复杂动作拆镜；少做正面说话，避免增加口型环节。每张首帧都要核对脸、服装、场景、手和道具。

## 3. 配音、时长与提示词审查
读 [narration.md](references/narration.md)、[review.md](references/review.md)。
- 先运行 `speech.py PROJECT`：EdgeTTS 逐镜配音与词级边界，测量实际音频，再更新镜段整数秒数。未变更的配音直接复用，不固定再跑 Whisper。超过上限先拆旁白，不截断声音。
- Grok 的 prompt 只描述画面/动作/运镜，不把画外旁白当作人物对白；旁白模式提交 generate_audio=false，最终由本地配音。
- 检查总时长和剧本覆盖；`check.py source-hash/validate/fingerprint`，按 review.md 写 reviews.json。最多两轮自动修正，仍有问题报告具体阻碍，不无限重写或付费抽卡。

## 4. Grok 视频与选片
读 [generation.md](references/generation.md)。`video.py plan` 可检查不含图片数据的请求摘要；`submit/poll/download` 生成、续查和落盘。默认模型在 provider.json，可按官方价格和样片效果调整，不臆测服务可用性。

提交结果不明不能盲目重发；下载失败只重下载；显式 --retake 才新生成。实际看过角色、动作、连续性后 `approve --note`。旁白声音也须听核，但没有原生对白不必检口型；未检查标记待检，不凭首帧宣称视频合格。

## 5. 字幕、混音与交付
读 [editing.md](references/editing.md)。`edit.py PROJECT` 自动根据选片裁切、逐镜旁白、真实词级时间戳制作 SRT/ASS、少量关键词高亮、SFX 定位、BGM 压低和字幕烧录。默认硬切，避免转场破坏时长和动作；不做自动卡点或视觉事件识别的虚假承诺。

设置 edit.in/out 前核对旁白完整性。SFX.at 是实际核实的镜内时间，不把剧本预估当成已实现动作时刻。最后全片看听，在 outputs/qc.md 标 pass/fail/未检查；导出成功不等于审美和连续性已验收。--preview 允许缺镜占位，不能当正式成片；--no-burn 仅生成字幕文件。

## 修改
- 改剧本后重核分镜，再更新 script_sha256，不只改 hash 绕过审查。
- 改旁白/音色先重配；改首帧/参考图先重审。审查指纹变化后重新预审，生成指纹变化的镜头才重拍。配音文件本身变更会被检查。
- shots.json 保存创作/选片；tasks.json 保存视频状态；assets.json 保存美术候选。保留旧素材，不手改失败为成功；提交结果不明的核查恢复见 generation.md。
- 支持仅编剧、美术、分镜、配音、审查、继续任务、局部重拍、重新剪辑；只读对应参考文件。
