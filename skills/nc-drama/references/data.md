# 最小数据

project.json 保存画幅/规格、统一风格、人物、tts、subtitles、bgm。新项目 narration 模式；旧 native/external 可继续使用。assets.json 是定妆/场景/道具/首帧清单（见 assets/art.example.json）。角色性格、关系、外观等由 Codex 按剧本补充到 project.characters。

shots.json：
```json
{
  "schema_version": 1,
  "script_sha256": "check.py source-hash 的输出",
  "required_beats": ["B001"],
  "shots": [{
    "id": "S001", "beat_refs": ["B001"], "seconds": 5,
    "purpose": "揭示门外有人", "visual": "夜晚走廊，林夏在左，门在右",
    "action": "停步转头", "camera": "中景固定，焦点移向门缝",
    "start_state": "握钥匙向右走", "end_state": "停住看门",
    "characters": ["C01"], "references": [],
    "first_frame": "assets/实际导入或生成的首帧.png", "art_refs": ["F001"],
    "narration": "她忽然发现，门外的脚步停了。", "dialogue": [],
    "highlights": ["脚步"], "sfx": [],
    "prompt": "根据首帧，林夏缓缓停步向门缝看，保持角色面貌服装和走廊布局，中景固定，仅轻微动作，不说话，不生成字幕。",
    "selected_take": null, "edit": {"in": 0, "out": null}
  }]
}
```

示例路径不能直接当成真实素材。已导入首帧可以不设 art_refs；若使用美术库绑定则自动写引用并检查上游变化。每拍按序归属一镜；编号须在 script.md 实际存在。人物真实对白用其他声音路线或另行适配，不在旁白路线假装对口型。

speech.py 自动写 shot.speech（音频、边界时间戳、hash、实际时长），video.py 写 tasks.json；不手工编造成功状态。所有本地媒体路径相对项目根且限制在项目内；保留版本。
