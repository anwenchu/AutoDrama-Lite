---
name: nc-drama-review
description: 审查短剧剧本、美术、分镜提示词、实际视频及成片，输出带证据和严重级别的问题记录；不以自评标签代替检查。
---

# 短剧审查

本技能属于 AutoDrama-Lite 专业套件。先读 [共享运行与阶段交接](../nc-drama/references/runtime.md)。共享执行脚本位于真实同级目录 nc-drama/scripts，禁止复制引擎或另维护一套状态。若套件不完整，明确缺失项。

输入：指定项目与审查范围，读取 status.py 的当前版本状态。读 [审查标准](../nc-drama/references/review.md)。

职责：
1. 分开进行结构检查与语义检查。脚本字段合法只证明结构；还要核对节拍覆盖、台词说话人、动作因果、空间与生成提示词的一致性。
2. 图像审查实际看参考图和首帧；视频审查实际看运动与衔接、听旁白与声音。只看到静帧时，不得给动态动作/声音通过。
3. 每条问题记录 artifact/镜号、severity（blocker/major/warning/info）、证据、建议和 status（open/resolved）。不要直接重写被审查的剧本或提示词；交给对应专业技能修复，再复查。
4. 生成前通过需 script/art/director 的有效分阶段记录；运行 validate 和 review.py preflight。不能靠写一个 pass 绕过缺失资产或上游审查。
5. 逐镜通过后才 video.py approve --take ID --note，图片通过后 art.py approve --candidate ID；可比较历史候选，不默认最新版本最好。
6. 成片检查叙事、角色、动态衔接、完整音频、字幕和导出规格；技术预演不能当正式交付。没有相应检查能力时写未检查，不标通过。

产物：项目内 findings JSON 与 reviews.json 的版本绑定记录。review.py 支持 --findings 项目内路径；有未解决 blocker/major 时程序拒绝 pass。过期结果需复审，不复制旧意见。
边界：不虚构独立专家或用户已确认；可以由当前Codex单独进行一次审查，不强制启动多个Agent。
