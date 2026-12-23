# Grok 视频

新项目自动写入官方 REST 配置 provider.json，默认 grok-imagine-video-1.5-lite、720p；可换模型，正式调用前查官方能力/价格。官方参考：
- https://docs.x.ai/developers/model-capabilities/video/generation
- https://docs.x.ai/developers/model-capabilities/video/image-to-video

本地首帧通过 PNG/JPEG/WebP data URI 进入 image.url，不需要公共图床；角色定妆图和场景图先合成首帧，不能把它们随便当成视频第一帧。无首帧允许文生视频，但已列参考图时要求明确 first_frame。

```text
video.py frame PROJECT S001 /absolute/first-frame.png
video.py plan PROJECT S001             # 请求摘要；不联网不计费
video.py submit PROJECT S001           # 总预算+workflow范围授权+预审+样片/批次门槛
video.py poll PROJECT S001             # 单次查询；后续可再执行
video.py download PROJECT S001
workflow.py inspect PROJECT --file drafts/take-check.json
video.py approve PROJECT S001 --note "实际检查结论"
video.py status PROJECT
```

POST /v1/videos/generations 返回 request_id；GET /v1/videos/{request_id} 得 pending/done/failed；done 的 video.url 是临时地址，及时下载。原生对白模式generate_audio=true，精确角色台词进入prompt，剪辑保留音轨；当前1.5-lite官方文档支持原生口型对白，但不支持参考音色锁定。只有显式旁白模式generate_audio=false，合成才丢弃原视频音轨。视频输入是 1–15 整数秒，不把 5–10 秒创作偏好当成 API 上限。

下载失败保留远端 ID，重跑 download，URL 过期可重新 poll。提交超时/崩溃留 submitting/submission_unknown，不能自动重提：先控制台核查已有任务，有ID后使用video.py recover --take ID --remote-id 核实ID --note 证据，再poll；查明没受理且用户另行明确授权本次新提交后，才能创建新尝试，不删除历史冒充新任务。--retake 是明确新生成，可能再次计费。

无 API 可 export 提示词并 import PROJECT S001 VIDEO；导入也要媒体验证与选片。串行操作、无常驻 worker，下次会话恢复已有任务即可。保留旧 generic JSON bridge 兼容旧项目，但无需新建供应商架构。

## 修复后的费用与恢复行为

每次submit/generate先执行结构化授权和报价检查，再写charges.json预留费用，最后请求API。budget_note只供说明，不能授权。价格未知/过期、未授权或余额不足会在联网前停止。见runtime.md。

401/400/403/422/429等明确拒绝记submission_rejected，修正后也须用户另行明确授权本次新提交，不能自动重试；超时/408/5xx仍视为结果不明。所有费用预留保守保留，核实账单后才能settle，不自动假定失败免费。

poll/download依靠保存的任务和provider快照，不依赖当前首帧仍存在。用 --take ID 可恢复历史任务；用recover和已核实远端ID处理未知任务，不需手改JSON。

付费范围授权、代表性连续样片、一次风格确认、逐批/切点门槛与检查JSON见[production.md](production.md)。--retake仅表示新请求，不是重拍授权；无一次性授权时在请求/预留前拒绝。
