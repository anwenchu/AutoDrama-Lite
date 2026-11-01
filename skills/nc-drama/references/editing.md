# 自动剪辑与声音

`python3 BASE/scripts/edit.py PROJECT [--preview] [--no-burn]`。

默认 narration 路线：选中当前版本且通过视听检查的 take，按 shots 顺序裁切 → 统一画幅帧率/等比补边 → 逐镜加入配音和留白 → 硬切 → 根据同一时间轴生成 SRT/ASS → 可选 BGM 压低 → 字幕烧录。中间音频用 PCM 避免多段 AAC 编码延时累积。actual seconds 以裁切后整帧时长为准，禁止截断旁白。

- edit.in/out：视频源入出点，旁白相对最终镜段开头播放，不随视频源入点一起裁掉。out=null 默认计划镜长，不能让生成尾巴任意延长时间轴。
- subtitles：font（需系统有该字体/中文 glyph）、font_size、max_chars、burn。pysubs2 生成 ASS，FFmpeg/libass 渲染。--no-burn 保留独立字幕；不要把缺字体导致的方块当成功。
- shot.highlights：少量关键词，逐句字幕内上色，不伪造逐字卡拉 OK 时间。
- shot.sfx：[{"file":"audio/door.wav","at":1.2,"gain":0.6}]。at 是裁切后镜内时间；要实际核实，脚本不理解动作何时发生。
- project.bgm：{"file":"audio/music.mp3","gain":0.12}，自动循环/裁切，主音轨触发 sidechaincompress 压低音乐。声音来源需用户有权使用；不自动下载不明音乐。

输出版本化 final/preview MP4、ASS、SRT、JSON manifest。manifest 标 qc=pending；实际全片检查后另写 qc.md。不生成 BGM/SFX 素材、不自动做节拍检测、不声称修复了角色漂移。人物场景不连续要修图或重拍，淡入淡出不能代替。

旧项目兼容 native（保留原音）和 external（使用 audio/mix.wav），自动旁白字幕仅在 narration 模式启用。

新导出manifest保存输入指纹。完成实际全片检查后通过review.py post记录证据；后续视频选片、入出点、配音、字幕或音乐改变，会使成片状态显示过期。预算备注变化不应要求重渲染。
