# Grok 与 Seedance 视频

独立项目 `check.py init PROJECT --model 模型ID --resolution 720p` 自动生成 `provider.json`。默认 Grok 1.5 Lite。可用的模型 ID、分辨率和密钥配置见[项目配置](../../../README.md#模型与-api-配置边界)。看板管理的普通项目通过「项目设置 → GPT 与视频模型」切换。保存后从下一次新提交生效，已发出的请求沿用原配置。

本地首帧用 PNG、JPEG 或 WebP 数据 URI 传入。角色定妆图和场景图用于设计首帧，不能代替已审查的镜头首帧。看板视频必须使用已接纳并绑定的首帧。独立项目有参考图时须明确 `first_frame`。

```text
video.py frame PROJECT S001 /absolute/first-frame.png
video.py plan PROJECT S001             # 请求摘要；不联网不计费
video.py submit PROJECT S001           # 镜头范围授权、预审、样片与批次门槛
video.py poll PROJECT S001             # 单次查询；后续可再执行
video.py download PROJECT S001
workflow.py inspect PROJECT --file drafts/take-check.json
video.py approve PROJECT S001 --note "实际检查结论"
video.py status PROJECT
```

- Grok 的 `XAI_API_KEY` 仅用于 xAI 视频接口。原片 1–15 整数秒，首帧放入 `image.url`。提交返回 `request_id`，完成时从 `video.url` 下载。
- Seedance 的 `ARK_API_KEY` 用于火山方舟。原片 4–15 整数秒，`content` 中附 `role=first_frame` 的图片。提交返回 `id`，状态为 `succeeded` 后从 `content.video_url` 下载。Fast 不接受 1080p。
- 原生对白模式使用 `generate_audio=true`，按角色保留台词，实片逐镜核对声音和口型。短于最小生成时长的表演用 `edit.in/out` 选择剪入窗口，不改对白和成片节奏。

下载失败保留远端 ID，重跑 download，URL 过期可重新 poll。提交超时/崩溃留 submitting/submission_unknown，不能自动重提：先控制台核查已有任务，有ID后使用video.py recover --take ID --remote-id 核实ID --note 证据，再poll；查明没受理且用户另行明确授权本次新提交后，才能创建新尝试，不删除历史冒充新任务。--retake 是明确新生成，可能再次计费。

无 API 可 export 提示词并 import PROJECT S001 VIDEO；导入也要媒体验证与选片。串行操作、无常驻 worker，下次会话恢复已有任务即可。保留旧 generic JSON bridge 兼容旧项目，但无需新建供应商架构。

## 提交与恢复

每次新提交前核对所选模型、时长、分辨率、首帧、用户授权、版本、审查和已有任务。已生成或在途的视频保留原记录。切换服务商不转移旧任务，不重置进度，不能借此自动重拍。

401/400/403/422/429等明确拒绝记submission_rejected，修正后也须用户另行明确授权本次新提交，不能自动重试；超时/408/5xx仍视为结果不明。禁止自动重发或改号重试。

poll/download依靠保存的任务和provider快照，不依赖当前首帧仍存在。用 --take ID 可恢复历史任务；用recover和已核实远端ID处理未知任务，不需手改JSON。

付费范围授权、代表性连续样片、一次风格确认、逐批/切点门槛与检查JSON见[production.md](production.md)。--retake仅表示新请求，不是重拍授权；无一次性授权时在提交前拒绝。
