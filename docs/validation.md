# 验证记录

更新：2026-11-02。

- 官方 skill-creator quick_validate.py：通过。
- 21 项测试通过：原有任务恢复、重复提交拦截、剧本/素材变更失效、缺镜拦截，新增 Grok 官方请求/轮询契约、首帧 data URI、定妆参考派生失效、EdgeTTS 缓存/长旁白处理、字幕时间轴与高亮。
- 两项真实 FFmpeg 测试：多镜段缩放补边/补静音/拼接及解码；旁白、SFX、主音轨触发 BGM 压低、ASS 烧录及视频/音频解码。字幕渲染测试还检查了输出画面中的字幕像素。
- EdgeTTS 实际在线烟雾测试：一句非敏感中文旁白成功返回 MP3 和 7 个词级边界。样例仅保存在本地 work，不上传，不代表所有音色/网络环境均稳定。
- 当前环境缺少独立 FFprobe，测试中媒体探测以已知 fixture 元数据替代；真实 FFprobe 尚需在使用环境验证。脚本正式运行需要它。
- Grok 图片/视频使用官方 REST 契约的离线模拟测试，未调用付费 API，也未验证真实图像/视频美学质量。定妆和视频 approve 是记录实际审查，不是自动身份一致性算法。

标准测试：
```bash
python -m unittest discover -s tests -v
```

其中字幕测试需要 requirements.txt，真实渲染测试额外需要 imageio-ffmpeg（可选测试依赖，不是正式工作流依赖）；未安装时相关项跳过。正式渲染使用用户环境的 FFmpeg/FFprobe。
