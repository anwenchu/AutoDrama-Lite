# 旁白配音（显式选择的可选路线）

仅audio_mode=narration且非dialogue短剧时使用。原生对白不用本脚本，也不为其预生成EdgeTTS解说。

`python3 BASE/scripts/speech.py PROJECT [--shot S001]`。默认 EdgeTTS zh-CN-XiaoxiaoNeural；project.tts.voice/rate 配置默认音色和语速，shot.voice 可覆写。仅用于旁白/内心独白/画外音；多人要区分音色时拆成独立镜段，不默认加口型。

shots.narration 是最终念出的文字；dialogue=[]。narration 在 script.md 中有来源，但不要求进入视频 prompt，避免人物张嘴复述。shot.seconds 初步估算，最低时长为 ceil(开头留白+实际音频+结尾留白)，已有更长导演镜长保留，最低默认 5 秒，上限 project.max_shot_seconds（Grok 和 Seedance 的上限均为 15 秒）。超过则保留音频并提示拆镜，不能强行加速/截断。

保存 audio/S001-版本.mp3、.words.json 及 shot.speech 的内容指纹；相同文字音色和有效文件直接复用。边界使用 EdgeTTS WordBoundary 实测时间，100ns 转秒，不猜测每字时长；最终中文断句可再人工/Codex优化。文本标点可能被 TTS 规范化，最终仍须听核，字幕不伪装成原音未说出的内容。

EdgeTTS 是在线服务客户端，不是离线模型或微软承诺稳定性的正式免费 API。有限重试、保存成功结果；不可用时明确报告，可导入合法音频和真实时间戳适配，不捏造时间戳。

默认不跑 Whisper。只有外部录音、原生对白或时间戳不可靠时才另做转录/对齐。

时长规则已修正：程序仅在镜段放不下配音时建议/扩展到最低可执行长度，缓存复用也保留导演设定的更长镜长。纯旁白改写且画面、视频提示词、镜长不变时，不自动让视频失效；配音和总审查仍需更新。
