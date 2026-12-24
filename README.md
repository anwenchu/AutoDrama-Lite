# AutoDrama-Lite：个人对白短剧工作流

## 专业创作工作流（enterprise-v1）

新项目默认启用创作门槛。观看承诺与人物策略 → 完整剧本与因果升级 → 当前版本创作审查 → 分镜表演/对白/声音与能力方案 → 提示词编译与导演审查 → 已有美术/授权/预审 → 代表性连续样片 → 分批生成与实际拼接验收 → 正式全片视听验收。

详细数据格式、命令和停止条件见[创作与执行契约](skills/nc-drama/references/creative-quality.md)。剧本产出script.md＋creative.json，导演产出含performance/sound/execution的shots.json，审查产出creative-reviews.json与原有reviews.json。检查器能阻止缺失、过期和未审查交接，不能自动证明剧情精彩。

```text
python skills/nc-drama/scripts/quality.py enable PROJECT
python skills/nc-drama/scripts/quality.py validate PROJECT --stage script
python skills/nc-drama/scripts/quality.py binding PROJECT --stage script
python skills/nc-drama/scripts/quality.py assess PROJECT --file drafts/creative-script-r02.json
python skills/nc-drama/scripts/quality.py compile PROJECT
python skills/nc-drama/scripts/quality.py binding PROJECT --stage director
python skills/nc-drama/scripts/quality.py assess PROJECT --file drafts/creative-director-r02.json
python skills/nc-drama/scripts/quality.py metrics PROJECT
```

enable用于旧项目显式迁移；新项目无需重复。binding值必须写入针对该版本真实检查的报告。评估通过后仍需原review.py阶段记录与媒体验收；上述命令不调用付费服务。

这是单机生产流程的创作门槛升级；不是已交付多租户企业平台或已证明高成片率。队列服务、持久化事务、权限隔离、监控与灾备仍需工程实现及运营验证。


**人物对白剧本 → 定妆/场景/首帧 → Grok 或 Seedance 原生对白视频 → 实际声音审查/字幕对齐 → FFmpeg合成。**

新项目默认角色对白与原生音轨；用户明确选择解说、口述或旁白时，才启用EdgeTTS旁白路线。

Codex 做创作和决策，脚本可靠执行。没有数据库、Web 后台、UI 自动化或多 Agent 框架。

## 在 Codex 中用

本仓库 `.agents/skills/` 将六个技能链接到 `skills/`，当前项目可使用：

> 使用 $nc-drama，把我的故事做成一集 60 秒竖屏对白短剧。先写剧本、人物设定、定妆与场景出图计划，不调用付费服务。

后续可说“生成 C01 定妆图”“继续这个项目”“重拍 S003”“只重新配音/剪辑”。若会话未发现 skill，直接让 Codex 读取 `skills/nc-drama/SKILL.md`。

## 环境

Python **3.12+**（当前锁定的 pysubs2 要求），FFmpeg **含 libass**、FFprobe 和可显示中文的字体。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
# 编辑 .env，Grok 填 XAI_API_KEY，Seedance 填 ARK_API_KEY
```

FFmpeg/FFprobe 可设 `FFMPEG_BIN` / `FFPROBE_BIN`。自动从项目目录 `.env` 读取密钥；其次读取命令工作目录 `.env`，已有环境变量优先。仅支持 KEY=value 和可选成对引号，不执行 shell 或变量展开。macOS 默认字幕字体 PingFang SC；其他平台在 project.subtitles.font 设置已安装字体。安装脚本依赖不等于系统已安装 FFmpeg。

## 一次制作

下列命令从仓库根执行，创作文件和预审由 Codex 按 skill 填写。

```bash
python skills/nc-drama/scripts/check.py init projects/my-drama
```

1. 编写 `source.md`、带 B001 编号的 `script.md`、`shots.json`。角色台词写`dialogue`并逐字进入prompt，明确谁说、对谁说及听者反应；`narration`留空。需要旁白时显式切换模式。
2. 编写 `assets.json`：角色定妆、场景、必要道具和逐镜首帧。格式见 `skills/nc-drama/assets/art.example.json`；统一 style，角色先定形，再派生首帧。
3. 导入或生成图片，实际看图批准，再绑定首帧。

```bash
python skills/nc-drama/scripts/art.py plan projects/my-drama C01
# 使用内置 GPT Image 出图；记录上面输出的 fingerprint
python skills/nc-drama/scripts/art.py import projects/my-drama C01 /absolute/角色.png --fingerprint 实际计划fingerprint
python skills/nc-drama/scripts/art.py approve projects/my-drama C01 --note '实际检查结论'
# 场景 L01 和首帧 F001 同样先 plan、内置出图、带 fingerprint 导入并批准
python skills/nc-drama/scripts/art.py bind projects/my-drama F001 S001
# 已有镜头首帧可直接导入，不必走美术库
python skills/nc-drama/scripts/video.py frame projects/my-drama S001 /absolute/首帧.png
```

4. 原生对白先规划说话窗口、可见嘴型和动作，完成导演/提示词审查；声音随视频生成，生成后再测真实时长。显式旁白路线才执行speech.py。

```bash
 # 仅显式旁白项目：python skills/nc-drama/scripts/speech.py projects/my-drama
python skills/nc-drama/scripts/check.py source-hash projects/my-drama
python skills/nc-drama/scripts/check.py validate projects/my-drama
python skills/nc-drama/scripts/check.py fingerprint projects/my-drama
```

`source-hash` 结果写入 shots.script_sha256 前先复核剧本与分镜。实际审查后用 review.py 记录 script/art/director 阶段，再记录 preflight；不手写汇总 pass（详见 skills/nc-drama/references/review.md）。配音后总时长偏差过大需调节剧本/目标，不强行截断音频。

5. 预览请求。`plan` 不联网。完成[制作约定和镜头范围授权](skills/nc-drama/references/production.md#范围授权与重拍)并通过预审后才能提交。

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

输出MP4和manifest。显式旁白路线自动输出SRT/ASS；原生对白需要后续实际转录/对齐，目前不自动生成原生对白字幕。根据 `edit.in/out` 裁切；可选 `sfx`、`bgm` 自动对位和压低音乐；默认硬切。全片看听后写 `outputs/qc.md`。`--preview` 缺镜占位，`--no-burn` 仅输出字幕文件。

## 目录

```text
projects/my-drama/
├── project.json      # 人物、风格、音色、字幕、BGM 和制作策略
├── source.md / script.md
├── assets.json       # 定妆/场景/道具/首帧及候选、引用和审查
├── shots.json        # 旁白、镜头、首帧、配音缓存、选片和裁切点
├── reviews.json      # 当前内容的生成前审查
├── tasks.json        # 视频任务 ID、素材与状态
├── provider.json     # Grok 或 Seedance 的视频配置，密钥只从环境读取
├── assets/           # 所有图片候选
├── audio/            # 配音、词级边界、用户提供的 BGM/SFX
├── videos/           # 视频候选
└── outputs/          # 版本化成片、字幕和报告
```

## 已验证与边界

- 视频默认使用 Grok 1.5 Lite，可选 Seedance 2.0 或 Fast。角色、场景、道具和首帧继续使用内置 GPT Image，经 `art.py plan → 内置出图 → import → approve → bind` 进入项目。`provider.json` 默认 `image_provider: "builtin"`。视频密钥只用于对应的视频服务。
- EdgeTTS 实际在线样例已返回音频及词级时间戳；成功配音缓存复用。它仍依赖在线服务可用性。
- 本地字幕、音效、BGM 压低与真实 FFmpeg 渲染已测试。视频生成与下载可在本地模拟验证；内置 GPT Image 工作流尚未做实际出图验收，**没有调用真实付费 API**。
- 首帧不保证视频绝对不漂移；approve 记录实际看图/看视频的结论，并非自动美学识别。动态质量、中文发音/字幕、角色连续性仍须检查。
- 提交前核对当前镜头的授权、版本、首帧、审查和已有任务。结果不明时先恢复原任务，下载失败仅重新下载。独立项目没有常驻 worker。
- 不自动生成/下载 BGM/SFX，不自动做复杂卡点或口型修复；可导入用户素材。显式旁白及external路线仍支持。

[来源与取舍](docs/research.md) · [验证记录](docs/validation.md)

## 专业技能与实际进度（修复版）

| 调用 | 职责 |
|---|---|
| `$nc-drama` | 总控：查看进度、恢复任务、范围授权、专业交接 |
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

### 视频授权

独立项目按[制作约定](skills/nc-drama/references/production.md#范围授权与重拍)记录用户已明确同意的镜头范围，工作台项目由本机服务核对提交许可。已有视频、在途任务和结果不明的请求都不得自动重发。优先复用已有素材。重拍须针对具体镜头、原片和本次方案另行取得明确授权。

### 修改与恢复

- 更换首帧替换当前引用并保留历史；配音复用保留导演镜长。
- `video.py approve/poll/download ... --take ID` 选择或恢复历史候选。
- `art.py approve/download ... --candidate ID` 选择或恢复历史图片。
- `video.py recover PROJECT SHOT --take ID --remote-id 已核实ID --note 证据` 恢复未知提交。
- 明确401等拒绝与超时/5xx分开处理；恢复下载不要求原参考图仍在。

旧项目保留原格式兼容，但不会伪装为已有分阶段审查；需要时完成对应阶段并将 project.review_policy 设为 staged。示例、工作缓存和用户原有改动均保留。

## 模型与 API 配置边界

新项目默认 Grok 1.5 Lite、720p。独立项目可在初始化时指定模型，例如 `python skills/nc-drama/scripts/check.py init projects/my-seedance --model doubao-seedance-2-0-260128 --resolution 720p`。将对应的密钥放在环境变量或本机 `.env`，不要把值写进项目或版本库。

| 模型 | 模型 ID | 单条原片 | 分辨率 | 密钥 |
|---|---|---|---|---|
| Grok 1.5 Lite | `grok-imagine-video-1.5-lite` | 1–15 秒 | 480p、720p、1080p | `XAI_API_KEY` |
| Grok 1.5 标准版 | `grok-imagine-video-1.5` | 1–15 秒 | 480p、720p、1080p | `XAI_API_KEY` |
| Seedance 2.0 | `doubao-seedance-2-0-260128` | 4–15 秒 | 480p、720p、1080p | `ARK_API_KEY` |
| Seedance 2.0 Fast | `doubao-seedance-2-0-fast-260128` | 4–15 秒 | 480p、720p | `ARK_API_KEY` |

工作台普通项目可随时在「项目设置 → GPT 与视频模型」保存模型和分辨率，下一次新提交使用新配置。正在提交或生成的任务按原服务商和原任务编号继续查询、下载，完成前请保留相应密钥。原剧本、素材、进度和审查记录保留。若有未拍的 3 秒镜头要改用 Seedance，须先延长原片至至少 4 秒，保留剪入窗口并重新审查。切换模型不会自动重拍或放宽预审，已确认的重试若规格变化须重新确认。

引擎通过 `provider.json` 选择视频服务。请求格式、地址、任务状态和响应字段由对应的[视频适配器](skills/nc-drama/references/generation.md)处理。首帧和共享参考仍走内置 GPT Image。

图片导入现在必须提供生成前 plan 的 fingerprint；已有本地素材也先 plan、核对素材符合当前设定，再带该版本导入。历史图片候选和任务记录不删除、不重写，仍可批准或恢复下载。

## 防止返工的制作门槛

独立项目的首拍采用“制作约定 → 代表性连续样片 → 一次用户风格确认 → 每批1—3镜及相邻拼接验收 → 全片视听验收”。首拍授权不涵盖重拍。workflow.py约束样片范围、一次性付费范围、分批推进、实际检查记录和切点覆盖；旧项目未接入时仍可查询/下载/本地预演，新提交会停止。

- 相邻镜头说明时间/地点、人物与视线、动作/道具、视觉连接、声音连接和观众定位依据；转场特效不能替代连续性。
- workflow.py assemble用现有候选真正拼接样片/序列；inspect绑定实际文件、素材、剪辑、图层和声音版本，不能用ASR/静帧/一句note批准。
- video.py submit --retake须独立的一次性镜头授权；失败/超时不自动恢复权限或退款。approve须实际逐镜inspect通过；正式导出需全部切点有效，post pass还须当前整片实际inspect。
- 代码能检查状态和证据绑定，不能保证模型质量或证明人工看听过。缺少能力就如实停在未检，不能把技术完成当短剧合格。

完整计划/检查JSON和命令见[制作门槛](skills/nc-drama/references/production.md)，接切设计见[连续性](skills/nc-drama/references/continuity.md)。本地configure/assemble/inspect/status不调用付费生成API。
