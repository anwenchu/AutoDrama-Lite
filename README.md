# AutoDrama-Lite：个人旁白短剧工作流

**剧本与人物 → 定妆/场景/首帧 → EdgeTTS 配音与时间戳 → Grok 视频 → ASS 字幕与 FFmpeg 合成。**

Codex 做创作和决策，脚本可靠执行。没有数据库、Web 后台、UI 自动化或多 Agent 框架。

## 在 Codex 中用

本仓库 `.agents/skills/` 将六个技能链接到 `skills/`，当前项目可使用：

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

`source-hash` 结果写入 shots.script_sha256 前先复核剧本与分镜。实际审查后用 review.py 记录 script/art/director 阶段，再记录 preflight；不手写汇总 pass（详见 skills/nc-drama/references/review.md）。配音后总时长偏差过大需调节剧本/目标，不强行截断音频。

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
├── project.json      # 人物、风格、音色、字幕、BGM、预算授权与额度
├── source.md / script.md
├── assets.json       # 定妆/场景/道具/首帧及候选、引用和审查
├── shots.json        # 旁白、镜头、首帧、配音缓存、选片和裁切点
├── reviews.json      # 当前内容的生成前审查
├── tasks.json        # 视频任务 ID、素材与状态
├── charges.json      # 请求报价预留与已核实账单结算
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
- 结构化授权、费用报价和预留账本在API提交前执行；预算备注仅作说明。一次一镜，提交不明先查远端任务，下载失败只重下载。无常驻 worker，也无字节级续传。
- 不自动生成/下载 BGM/SFX，不自动做复杂卡点或口型修复；可导入用户素材。旧 native/external 项目仍支持。

[来源与取舍](docs/research.md) · [验证记录](docs/validation.md)

## 专业技能与实际进度（修复版）

| 调用 | 职责 |
|---|---|
| `$nc-drama` | 总控：查看进度、恢复任务、预算、专业交接 |
| `$nc-drama-script` | 编剧：故事、人物、节拍、旁白对白 |
| `$nc-drama-art` | 美术：角色定妆、场景道具、首帧一致性 |
| `$nc-drama-director` | 导演：场面调度、分镜、运镜、视频提示词 |
| `$nc-drama-review` | 审查：证据、问题清单、版本绑定验收 |
| `$nc-drama-post` | 后期：配音、字幕、声音、剪辑、交付 |

专业技能共用 `skills/nc-drama/scripts` 引擎与同一项目状态，不是复制多套代码。整套目录应一起安装；跨项目使用软链接复用仓库版本。无需强制多Agent。

个人全局安装：将本仓库六个 `skills/nc-drama*` 目录分别软链接到 `~/.agents/skills/`，目标使用仓库绝对路径；已有同名安装先检查，不能直接覆盖。仓库位置变化需更新链接。新技能若未出现在当前会话的 `$` 列表，请新建会话让 Codex 重新发现。调用示例：`$nc-drama-art 为这个项目设计角色定妆与场景`；`$nc-drama 查看这个项目的进度`。

用户说“查看进度”时，总控执行：
```bash
python skills/nc-drama/scripts/status.py projects/my-drama
```

显示草稿、批准资产、有效配音、视频选片、正式导出、过期审查、异常任务与下一步。`--write` 保存 progress.md，`--json` 提供机器可读数据；输出由实际文件计算，不靠聊天记忆。

新项目默认分阶段审查。实际审查后使用 `review.py PROJECT script|art|director|preflight|post --verdict pass|fail --note '具体证据'`，必要时 `--findings findings.json`；未解决重大问题不能通过。导出文件存在不等于验收通过。

### 付费预算

旧版“只有预算备注”已移除。未授权/零额度/未知报价在联网前拒绝提交。只有用户明确授权时，执行：
```bash
python skills/nc-drama/scripts/budget.py configure projects/my-drama --limit 3 --authorize
```
配置改变后需重做生成前审查。charges.json先预留每次请求的报价，重试也计入；未知结果不释放，确认账单后通过 settle 记录实际金额及证据。价格快照30天后失效。该机制约束本地按已核实报价的提交额度，不能保证服务商价格变化、税费等外部账单。

### 修改与恢复

- 更换首帧替换当前引用并保留历史；配音复用保留导演镜长。
- `video.py approve/poll/download ... --take ID` 选择或恢复历史候选。
- `art.py approve/download ... --candidate ID` 选择或恢复历史图片。
- `video.py recover PROJECT SHOT --take ID --remote-id 已核实ID --note 证据` 恢复未知提交。
- 明确401等拒绝与超时/5xx分开处理；恢复下载不要求原参考图仍在。

旧项目保留原格式兼容，但不会伪装为已有分阶段审查；需要时完成对应阶段并将 project.review_policy 设为 staged。示例、工作缓存和用户原有改动均保留。
