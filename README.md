# AutoDrama-Lite：个人旁白短剧工作流

**剧本与人物 → 定妆/场景/首帧 → EdgeTTS 配音与时间戳 → Grok 视频 → ASS 字幕与 FFmpeg 合成。**

Codex 做创作和决策，脚本可靠执行。没有数据库、Web 后台、UI 自动化或多 Agent 框架。

## 在 Codex 中用

本仓库 `.agents/skills/nc-drama` 链接到 `skills/nc-drama`，当前项目可使用：

> 使用 $nc-drama，把我的故事做成一集 60 秒竖屏旁白短剧。先写剧本、人物设定、定妆与场景出图计划，不调用付费服务。

后续可说“生成 C01 定妆图”“继续这个项目”“重拍 S003”“只重新配音/剪辑”。若会话未发现 skill，直接让 Codex 读取 `skills/nc-drama/SKILL.md`。

## 环境

Python **3.12+**（当前锁定的 pysubs2 要求），FFmpeg **含 libass**、FFprobe 和可显示中文的字体。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
export XAI_API_KEY='你的密钥'
```

FFmpeg/FFprobe 可设 `FFMPEG_BIN` / `FFPROBE_BIN`。`.env.example` 仅是示例，不自动加载。macOS 默认字幕字体 PingFang SC；其他平台在 project.subtitles.font 设置已安装字体。安装脚本依赖不等于系统已安装 FFmpeg。

## 一次制作

下列命令从仓库根执行，创作文件和预审由 Codex 按 skill 填写。

```bash
python skills/nc-drama/scripts/check.py init projects/my-drama
```

1. 编写 `source.md`、带 B001 编号的 `script.md`、`shots.json`。旁白写 `narration`，视频提示词只描述画面，少用正面对口型。
2. 编写 `assets.json`：角色定妆、场景、必要道具和逐镜首帧。格式见 `skills/nc-drama/assets/art.example.json`；统一 style，角色先定形，再派生首帧。
3. 导入或生成图片，实际看图批准，再绑定首帧。

```bash
python skills/nc-drama/scripts/art.py import projects/my-drama C01 /absolute/角色.png
python skills/nc-drama/scripts/art.py approve projects/my-drama C01 --note '实际检查结论'
# 有付费授权时也可 generate C01；场景 L01 和首帧 F001 同理
python skills/nc-drama/scripts/art.py bind projects/my-drama F001 S001
# 已有镜头首帧可直接导入，不必走美术库
python skills/nc-drama/scripts/video.py frame projects/my-drama S001 /absolute/首帧.png
```

4. 逐镜配音，使用真实音频长度规划镜长，再完成导演/提示词审查。

```bash
python skills/nc-drama/scripts/speech.py projects/my-drama
python skills/nc-drama/scripts/check.py source-hash projects/my-drama
python skills/nc-drama/scripts/check.py validate projects/my-drama
python skills/nc-drama/scripts/check.py fingerprint projects/my-drama
```

`source-hash` 结果写入 shots.script_sha256 前先复核剧本与分镜。实际预审通过后将 fingerprint 结果写入 reviews.json（详见 references/review.md）。配音后总时长偏差过大需调节剧本/目标，不强行截断音频。

5. 预览请求，获授权后生成和下载。`plan` 不联网、不计费。

```bash
python skills/nc-drama/scripts/video.py plan projects/my-drama S001
python skills/nc-drama/scripts/video.py submit projects/my-drama S001
python skills/nc-drama/scripts/video.py poll projects/my-drama S001
python skills/nc-drama/scripts/video.py download projects/my-drama S001
python skills/nc-drama/scripts/video.py approve projects/my-drama S001 --note '实际检查人物和动作连续性'
```

6. 全部镜头选定后自动合成：

```bash
python skills/nc-drama/scripts/edit.py projects/my-drama
```

输出 MP4、SRT、ASS 和 manifest。根据 `edit.in/out` 裁切；可选 `sfx`、`bgm` 自动对位和压低音乐；默认硬切。全片看听后写 `outputs/qc.md`。`--preview` 缺镜占位，`--no-burn` 仅输出字幕文件。

## 目录

```text
projects/my-drama/
├── project.json      # 人物性格外观、风格、音色、字幕、BGM、预算备注
├── source.md / script.md
├── assets.json       # 定妆/场景/道具/首帧及候选、引用和审查
├── shots.json        # 旁白、镜头、首帧、配音缓存、选片和裁切点
├── reviews.json      # 当前内容的生成前审查
├── tasks.json        # 视频任务 ID、素材与状态
├── provider.json     # 官方 Grok 配置，密钥只从环境读取
├── assets/           # 所有图片候选
├── audio/            # 配音、词级边界、用户提供的 BGM/SFX
├── videos/           # 视频候选
└── outputs/          # 版本化成片、字幕和报告
```

## 已验证与边界

- Grok 默认 `grok-imagine-video-1.5-lite`，静音图生视频；图片默认 `grok-imagine-image-2.0`，已选定妆/场景参考自动进入图片编辑请求。均可在 provider.json 调整，费用以官方为准。
- EdgeTTS 实际在线样例已返回音频及词级时间戳；成功配音缓存复用。它仍依赖在线服务可用性。
- 本地字幕、音效、BGM 压低与真实 FFmpeg 渲染已测试。Grok 图片/视频完成官方接口适配与模拟测试，**没有调用真实付费 API**。
- 首帧不保证视频绝对不漂移；approve 记录实际看图/看视频的结论，并非自动美学识别。动态质量、中文发音/字幕、角色连续性仍须检查。
- 预算备注由 Codex 遵守，尚无自动费用账本。一次一镜，不无限重拍；提交不明先查远端任务，下载失败只重下载。无常驻 worker，也无字节级续传。
- 不自动生成/下载 BGM/SFX，不自动做复杂卡点或口型修复；可导入用户素材。旧 native/external 项目仍支持。

[来源与取舍](docs/research.md) · [验证记录](docs/validation.md)
