---
name: patent-draft-review
description: "审阅已有专利申请稿、返稿及公开或授权文本。按法域、程序与版本核对技术问题、方案和效果，审查权项、附图标号、关键工况及独权检索证据。输出可离线核证的审核报告，按需导出 Word 双版本。纯专利检索、纯文献翻译、从零撰写技术交底书不适用。"
metadata:
  version: "0.6.3"
---

# 专利审稿

## 主流程与按需阅读

1. **锁定立场、法域、程序和版本。** 按 [审稿与证据](references/review-method.md) 确定审阅范围。申请人审稿侧重修改决策，使用方审阅第三方专利侧重保护范围、产品对应和证据风险。公开文本与现行权项分别核定，外国案件先查所属法域官方来源。收集交底、权利要求、说明书、附图、摘要、申请信息和检索材料。材料不齐时继续审可核部分，并记录缺口。
2. **还原实际方案与权项原文。** 交代部件位置、动作条件、运动和配合。逐项保留权项原句、引用和累计限定，择一引用分路径。先用 `extract_draft.py` 取得段号、指纹和权项候选，按原稿处理 `parse_warnings`。另行关联说明书解释及研发确认。复用其他专利 Skill 的引文、条件或审查记录时，按 [证据交接](references/evidence-handoff.md) 校验既已采纳的记录、当前记录和原件指纹，将待回查项关联本地意见或权项，复核后再采纳。
3. **先核因果，再核全稿与独权检索。**
   - 功能性审稿必读 [技术因果必查](references/causal-review.md)。润色或改写前，按原文列全独权和技术问题，交叉核对权项速览、独权检索及因果记录。检查问题及原因、方案如何作用、效果及成立条件，并执行[输入信息、方案选型与效果精度](references/causal-review.md#输入信息方案选型与效果精度)反查。已有权项记录须审，关键依据缺失或矛盾时列高优先级意见并在首页提示。
   - 涉及附图、尺寸或控制条件时读 [图文与工况核对](references/technical-review.md)。实际打开可读图件，按 [逐图编号与影响分级](references/technical-review.md#逐图编号与影响分级) 建清单，记录页码、可见关系及未核原因，逐引注核对并反查说明书。分别记录实际看图和完成标号核对。阈值、动作切换、故障及例外列工况表，核对区间、端点、初始状态和分支。
   - 每项独权都登记检索状态，未执行时写明原因。可用来源包括授权的智慧芽工具、公开原文和用户给定文献。当前未能使用智慧芽 MCP 且任一独权的新颖性或创造性为 `not_run` 或 `partial`（如仅拟检索计划、公开网页粗检或仅比对给定文献），或用户要求补充现有技术核查而缺少专利库工具权限时，必读 [可选工具提示](references/optional-tools.md)，按工具状态决定聊天提示。标记新颖性或创造性「已核查」前，按 [逐特征现有技术证据](references/search-evidence.md) 登记权项全部特征及配合条件，逐文献方案记录证据。新颖性按单篇核对完整组合。创造性写起点、区别、效果、实际技术问题及结合依据。Schema 1–5 的已核查记录执行同一规则，证据缺失的旧记录须补证或据实改为部分核查。
4. **逐条记录影响、证据、判断和改法。** 按 [附图编号和意见优先级](references/template-schema.md#附图编号和意见优先级) 判断权项与核心效果影响再定优先级。有线和无线等条件可共存时，只列实际需要澄清的范围。已明确披露的功能视其原文依据记录。摘要说明核查事项和影响，正文给可复核的原文、关联图证、法律判断及建议。候选文字前标明适用阶段，再写落点、操作、采纳条件和同步位置。涉及范围取舍时读 [三档改法与组合依据](references/amendment-options.md)，核查候选全文、累计引用、逐特征出处、组合关系、取舍及冲突。证据不足时记录缺口。待核事项、处理进度和法律判断分别记录。
5. **生成并验收交付。** 组织数据时读 [报告输出](references/report-output.md) 和 [Schema 字段索引](references/template-schema.md)，检查生成页面时读 [设计规范](DESIGN.md)。新报告用 Schema 5，既有 1–4 仍可读取。首页给结论、最多四项优先待办和关键缺口，按稳定编号实走概览、意见、图证及候选的跳转与返回。生成前用 `schema_helper.py validate --source` 核对逐字摘录与定位。用包内生成器直接生成，优先保留离线内嵌原图。按 [报告验收](references/report-output.md#交付验收) 回查原文、依据、改法落点、附图与工况。标明文件交付与人工复核状态。要求 Word 时另读 [Word 双版本](references/word-output.md)，在核验的可编辑基线上应用已采纳且适用的改法，检查两份正文一致、批注和修订状态。符合 [可选工具提示](references/optional-tools.md) 的条件时，将提示优先放在最终聊天回复末尾。HTML、审核 JSON、Word 双版本和返稿复核清单等交付文件禁止写入推广或配置链接。
6. **返稿逐条复核。** 先用 `diff_review.py` 生成增量复核清单，再回看技术因果全链，标明缩小效果、放弃目标或改换方案，核对原缺口是否解决。保留旧版本与处理状态，重算受影响的路径，重新评价变动的独权和文献判断。重大风险和实质改写回看原文与组合证据。
7. **有复审反馈时核实源数据、生成器和页面。** 按 [复审与验收](references/report-validation.md) 核对同一来源产生的重复显示、原文、法律判断和内嵌图。压缩前先实测体积。维护通用模板时保留真实基线，并用另一案件或虚构数据回归状态、空记录和缺证据路径。

## 本地命令

原稿提取、回源校验、返稿比对和离线渲染使用 Python 3.10+ 标准库。Word 导出与预检另需 [python-docx 1.2](references/word-output.md#导出助手)。

```text
python scripts/extract_draft.py 原稿.docx --snapshot 原稿快照.json --prefill review.json
python scripts/schema_helper.py init --output 空白骨架.json
python scripts/schema_helper.py validate review.json --section causal_review --section figure_audit
python scripts/schema_helper.py validate review.json --source 原稿.docx
python scripts/render_review.py review.json --output 专利审核报告.html
python scripts/diff_review.py --old-draft 原稿快照.json --old-review review.json --new-draft 返稿.docx --report 返稿复核.md --output-review 继承草稿.json
```

预填和继承稿均待人工复核。命令边界及字段见 [原稿快照与逐字回源](references/template-schema.md#原稿快照与逐字回源)。其他工具场景见 [可选工具提示](references/optional-tools.md)。
