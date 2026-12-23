# 定妆与美术：先定形，再拍戏

输入 script.md，Codex 提取实际人物、反复出现的场景、重要道具，写 assets.json。结构参考 assets/art.example.json（示例只供学习，不覆盖用户故事）。project.characters 记录角色 ID、姓名、性格、关系、经历、说话方式及外观；形象饱满首先来自剧本人物动机，不靠装饰堆砌。

## 最少必要图片

按[全片主线](film-story.md)把取景重点落到首帧设计。先用手机观看尺寸检视轮廓和明暗，确认最亮、最清楚或颜色最突出的物件值得吸引注意。让背景和道具支持人物处境。按片序并排看起幅，核对人物大小、视线去向、主光方向和遮挡是否把眼睛引向下一处信息。具体描述一处看见的依据和一处可能泄露后果的细节，写入原有美术审查。
1. 每位主要角色先一张脸部清楚的全身定妆；脸部重要时再补一张近景。正侧背/表情/换装只在实际镜头需要时从已定妆参考派生。
2. 每个反复出现的地点先一张无人场景图，固定空间布局、光线、年代和材质。必要时派生日/夜、不同机位。
3. 特写关键道具才单独出图。
4. 每镜从已选角色、场景及必要道具参考合成首帧。先检查脸、衣服、站位、持物手和场景，再投入视频费用。首帧画幅跟项目一致；定妆图可单独竖幅。

项目 style 统一色彩、画风、镜头质感和光线取向。优先少量关键参考，避免多图相互矛盾。多人场景要明确每张图对应谁，不允许脸部混合。

## 执行：GPT Image 出图，Grok 生成视频
默认使用会话内置 imagegen 工具生成角色、场景、道具和镜头首帧。先读取 imagegen 技能；此路径不需要 OPENAI_API_KEY，也不通过 XAI_API_KEY 出图。内置工具的额度/计费由宿主管理，不属于本地 Grok 预算账本，不意味着免费。

```text
art.py plan PROJECT C01              # 输出提示词、画幅、输入版本与参考图绝对路径
# 使用内置 imagegen 生成角色，将结果保存到当前项目
art.py import PROJECT C01 /absolute/角色.png --fingerprint <C01计划fingerprint>
art.py approve PROJECT C01 --note "实际检查脸型、全身服装、比例与气质"
art.py plan PROJECT L01
# 使用内置 imagegen 生成无人场景，保存后导入
art.py import PROJECT L01 /absolute/场景.png --fingerprint <L01计划fingerprint>
art.py approve PROJECT L01 --note "实际检查空间和灯光"
art.py plan PROJECT F001              # 按顺序列出已批准角色/场景参考
# 查看参考图，将参考交给 imagegen 合成首帧，保持身份和空间一致
art.py import PROJECT F001 /absolute/首帧.png --fingerprint <F001计划fingerprint>
art.py approve PROJECT F001 --note "与定妆和场景一致，手和道具可用"
art.py bind PROJECT F001 S001
```

plan 不生成图片、不调用网络、不预留费用。import 必须带生成前 plan 输出的 --fingerprint，缺失或过期会在存图前拒绝；生成前后不得改变本轮资产设定或参考；若有变化须重新 plan 和生成，不能把旧图片直接登记成新设定结果。生成完成必须保存项目内文件，再导入和实际检查；不把工具默认保存位置作为项目长期依赖。参考图需先实际查看，明确每张参考的角色和用途，遵守 imagegen 的参考传入限制。

provider.json 默认 image_provider=builtin，不再配置 Grok 图片模型和质量。旧项目即使留有 image_model，也不会自动走 Grok；generate 默认拒绝并提示 plan → imagegen → import。即使显式配置 image_provider=grok，也禁止提交新的图片生成；仅保留历史结果恢复和下载。工具不可用时说明阻塞，不能自动改用 Grok 或 OpenAI API/CLI。

所有候选保留，approve 记录真实图片检查，不代表算法保证身份一致。引用的图或设定变化，派生首帧及其视频需重新核对；程序拒绝过期美术引用。生成成功但下载/解码失败用 download，不再次付费生成。提交结果不明先核查，不删除候选记录重试。

首帧重新bind会替换当前frame引用，旧文件进入frame_history；不会把两个首帧同时当成当前首帧。--candidate ID 可以选择历史候选。

图片结果不明时，核实已有结果地址后 `art.py recover PROJECT ASSET --candidate ID --result-url URL --note 证据`，再download；只有供应商明确证实未受理时才 `resolve-rejected ... --note 证据`。恢复/下载不依赖已被修改的上游参考图；重新批准仍检查当前输入。
