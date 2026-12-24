# 定妆与美术：先定形，再拍戏

输入 script.md，Codex 提取实际人物、反复出现的场景、重要道具，写 assets.json。结构参考 assets/art.example.json（示例只供学习，不覆盖用户故事）。project.characters 记录角色 ID、姓名、性格、关系、经历、说话方式及外观；形象饱满首先来自剧本人物动机，不靠装饰堆砌。

## 从机位取图

新工作台项目优先取 `context.reference_plan`。views 汇总入画角色的取景需求，locations 把同一空间的取景排在一起，definitions 给出尚未登记的候选定义。只提交本轮真正用到的条目。补照按 `setup.portraits` 取同一人同一角度首条具体指令，给脸朝向、发际、服装和表演部位留依据。新项目 `art_brief=2` 的光源、是否遮挡和姿势由创作者决定，旧图沿用原计划与指纹。人物外形来自 project.characters 的 description，背景来自首次 setup.space。定妆图默认 2:3，场景和首帧沿用成片画幅。主图与同一人的补照写法如下。

```json
[
  {"id":"C01","kind":"character","references":[],"prompt":"三十多岁，颧骨略高，右眉尾浅一截。短发常压在耳后。水洗靛蓝工装，右袖口比左边浅，旧布鞋。"},
  {"id":"C01_FACE","kind":"portrait","references":["C01"],"prompt":"近正面，保留右眉尾、鬓角和工装领边的浅色车线"}
]
```

主图选定后，近脸用 `C01_FACE`、明确的侧脸用 `C01_PROFILE` 引用主图。补照不替换主图。动作起势可从 `{"id":"F_S001","kind":"frame","prompt":"@director","references":[]}` 直接取。设有 setup 时工作台按场景、各入画人、额外道具依次附图。近照未选定沿用已有主图。自定义造型或手写起幅按需要自行列全引用。只用实际计划的附件。

## 最少必要图片

先用[美术的选角与起幅方法](../../nc-drama-art/SKILL.md)把画面想清楚。在手机大小的画框里，把最亮、最清楚或唯一运动的位置让给这一刻的叙事重点。参考图给身份或空间，起幅给具体演法。用已有选择覆盖同一需求。

- 定妆图按实际入画人和所需角度合并。主照保全身关系，派生近照保眼口，侧脸留给靠轮廓认人的镜头。只听见的人不用出图。若已选角度不够表现特殊造型，手写首帧时带齐对应参考。
- 场景图从最宽的有效机位决定站位、演员能走的路径、远近识别物和自然光源。物件从人物如何使用它来选。普通物件沿用起幅描述，身份或结构决定情节才单独制图。
- `style` 统一摄影质感。`continuous_takes=1` 按 `references` 顺序标明用途。按本镜视点分清左与右、谁在前景、谁只占小块背景、谁只出声。对已选图，按实际可见内容修正未拍镜的握点和位置。
- 原有任务需要接纳时，把人物、位置和能否起演的实际依据一并交接。已接纳的合用参考直接复用。首帧、参考图各走自己的入口，避免同一张图反复要求生产。

## 执行：GPT Image 出图，Grok 或 Seedance 生成视频
默认使用会话内置 imagegen 工具生成角色、场景、道具和镜头首帧。先读取 imagegen 技能；此路径不需要 OPENAI_API_KEY，也不通过 XAI_API_KEY 或 ARK_API_KEY 出图。内置工具由宿主管理。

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

plan 不生成图片、不调用网络。import 必须带生成前 plan 输出的 --fingerprint，缺失或过期会在存图前拒绝；生成前后不得改变本轮资产设定或参考；若有变化须重新 plan 和生成，不能把旧图片直接登记成新设定结果。生成完成必须保存项目内文件，再导入和实际检查；不把工具默认保存位置作为项目长期依赖。参考图需先实际查看，明确每张参考的角色和用途，遵守 imagegen 的参考传入限制。

provider.json 默认 image_provider=builtin，不再配置 Grok 图片模型和质量。旧项目即使留有 image_model，也不会自动走 Grok；generate 默认拒绝并提示 plan → imagegen → import。即使显式配置 image_provider=grok，也禁止提交新的图片生成；仅保留历史结果恢复和下载。工具不可用时说明阻塞，不能自动改用 Grok 或 OpenAI API/CLI。

所有候选保留，approve 记录真实图片检查，不代表算法保证身份一致。引用的图或设定变化，派生首帧及其视频需重新核对；程序拒绝过期美术引用。生成成功但下载/解码失败用 download，不再次付费生成。提交结果不明先核查，不删除候选记录重试。

首帧重新bind会替换当前frame引用，旧文件进入frame_history；不会把两个首帧同时当成当前首帧。--candidate ID 可以选择历史候选。

图片结果不明时，核实已有结果地址后 `art.py recover PROJECT ASSET --candidate ID --result-url URL --note 证据`，再download；只有供应商明确证实未受理时才 `resolve-rejected ... --note 证据`。恢复/下载不依赖已被修改的上游参考图；重新批准仍检查当前输入。
