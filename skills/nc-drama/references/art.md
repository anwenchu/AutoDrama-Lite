# 定妆与美术：先定形，再拍戏

输入 script.md，Codex 提取实际人物、反复出现的场景、重要道具，写 assets.json。结构参考 assets/art.example.json（示例只供学习，不覆盖用户故事）。project.characters 记录角色 ID、姓名、性格、关系、经历、说话方式及外观；形象饱满首先来自剧本人物动机，不靠装饰堆砌。

## 最少必要图片
1. 每位主要角色先一张脸部清楚的全身定妆；脸部重要时再补一张近景。正侧背/表情/换装只在实际镜头需要时从已定妆参考派生。
2. 每个反复出现的地点先一张无人场景图，固定空间布局、光线、年代和材质。必要时派生日/夜、不同机位。
3. 特写关键道具才单独出图。
4. 每镜从已选角色、场景及必要道具参考合成首帧。先检查脸、衣服、站位、持物手和场景，再投入视频费用。首帧画幅跟项目一致；定妆图可单独竖幅。

项目 style 统一色彩、画风、镜头质感和光线取向。优先少量关键参考，避免多图相互矛盾。多人场景要明确每张图对应谁，不允许脸部混合。

## 执行
```text
art.py import PROJECT C01 /absolute/角色.png
art.py generate PROJECT C01
art.py download PROJECT C01          # 生成已成功但需恢复下载时
art.py approve PROJECT C01 --note "实际检查脸型、全身服装、比例与气质"
art.py generate PROJECT L01
art.py approve PROJECT L01 --note "实际检查空间和灯光"
art.py generate PROJECT F001          # 自动带入 C01/L01 已选参考图
art.py approve PROJECT F001 --note "与定妆和场景一致，手和道具可用"
art.py bind PROJECT F001 S001         # 绑定到视频镜头
```
generate 默认 xAI 图片 API，单张低质量档起步，实际画质不足再升级 provider.image_quality。使用真实 API 前核实价格、用户预算，不自动批量多抽。可以由会话可用的其他出图工具生成后 import；不依赖 Midjourney 自动化。脚本调用 xAI 是本地 HTTP 客户端，不需 imagegen 技能；如果使用会话的 imagegen 工具，遵守该工具及对应 skill。

所有候选保留，approve 记录真实图片检查，不代表算法保证身份一致。引用的图或设定变化，派生首帧及其视频需重新核对；程序拒绝过期美术引用。生成成功但下载/解码失败用 download，不再次付费生成。提交结果不明先核查，不删除候选记录重试。

首帧重新bind会替换当前frame引用，旧文件进入frame_history；不会把两个首帧同时当成当前首帧。--candidate ID 可以选择历史候选。

图片结果不明时，核实已有结果地址后 `art.py recover PROJECT ASSET --candidate ID --result-url URL --note 证据`，再download；只有供应商明确证实未受理时才 `resolve-rejected ... --note 证据`。恢复/下载不依赖已被修改的上游参考图；重新批准仍检查当前输入。
