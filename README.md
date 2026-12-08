# 专利审稿工具包

审阅专利代理稿或返稿时，这个 Skill 会对照权利要求、说明书和附图，把问题定位到具体段落，写出可以反馈给代理师的批注，并说明在什么条件下可以采用建议改法。

[看完整审稿报告](https://krismiao97.github.io/patent-review-kit/report.html#issue-EX-01) · [拿样稿试审](#拿一份样稿试审) · [安装与试用](#安装与试用) · [English](README.en.md)

## 审稿示例 · 找出代理稿漏写的控制条件

在这份虚构的申请前代理稿里，种苗箱用传感器测量光照，光照不足时自动开灯。

**代理稿原句**　说明书第 [0018] 段

> 照度低于 40 lx 时开启补光灯。照度高于 40 lx 时关闭补光灯。

**给代理师的批注**

> 第 [0018] 段漏写了读数正好等于 40 lx 的情况。请和控制研发核对程序，确认此时是开灯、关灯，还是保持原状态，并把实际动作补进这一段。另请确认刚上电、还没取得第一个有效读数时，灯默认是亮还是灭。

**确认后怎么改**　假如研发核实“正好 40 lx 时关灯，上电等待读数时也关灯”，可以保留原文第一句，把第二句改为下面两句。

> 照度**大于或等于** 40 lx 时关闭补光灯。控制器上电后至首次取得有效照度读数前，补光灯关闭。

图 1 可以核对传感器、控制器和灯的连接关系。具体灯态要由研发依据实际程序或工况记录确认。[查看样稿与图 1](patent-draft-review/examples/seedling-box/draft.md) · [查看审稿意见 EX-01 的两种候选改法](https://krismiao97.github.io/patent-review-kit/report.html#issue-EX-01)

## 拿一份样稿试审

1. [下载虚构样稿与附图](https://github.com/KrisMiao97/patent-review-kit/releases/download/v0.6.1/seedling-box-example.zip)，解压后把 `draft.md` 和 `figure-1.png` 一起交给已安装 Skill 的助手，保留两个文件的相对位置。
2. 发送下面这段指令。

   > 请用 patent-draft-review 审核种苗箱申请前样稿。核对权利要求、说明书和图 1，指出控制条件缺失的工况，引用原文位置，给出需要研发确认的事项及相应改法。只做稿内核查，交付离线 HTML 报告。

3. [打开预期报告中的 EX-01](https://krismiao97.github.io/patent-review-kit/report.html#issue-EX-01)，对照自己的报告，看是否找到了等值与首次上电两种工况，以及每种改法对应的研发确认条件。

[![虚构样稿的 EX-01 审稿意见，含说明书位置、判断依据与候选处理方式。](docs/preview.png)](https://krismiao97.github.io/patent-review-kit/report.html#issue-EX-01)

[公开试用页](https://krismiao97.github.io/patent-review-kit/) 可直接阅读，无需账号或上传文件。本次试审只核对所给稿件和图 1。[40 lx 英文示例](https://krismiao97.github.io/patent-review-kit/#example-en)

## 审稿能交付什么

| 手头的任务 | 报告里能看到什么 |
| --- | --- |
| 申请前审稿、复核返稿 | 沿权利要求的引用关系逐条核对限定，列出对应的说明书段落、附图和修改建议。 |
| 核对技术问题、方案与效果 | 说明方案怎样起作用、效果在哪些条件下成立，把关键证据缺口列在报告首页。 |
| 选择权利要求的改法 | 比较保守澄清、平衡限定和收窄后备方案，写明适用条件、保护范围取舍和实施例组合依据。 |
| 使用方审阅第三方专利 | 标明法域、文本版本和证据范围，结合产品事实定位待核问题。 |
| 核查独立权利要求的检索结果 | 分别记录新颖性、创造性的实际检索范围、证据和缺口。 |

审稿意见以可筛选的离线 HTML 报告交付，可跳转到证据并查看内嵌原图。如需 Word 批注版和清洁版，请提供可编辑的 DOCX，并明确采纳哪些修改。

## 安装与试用

**Codex**　进入要试用的项目目录，使用 Node.js 22.20 或更新版本运行 Skills CLI。

```sh
npx skills add https://github.com/KrisMiao97/patent-review-kit --skill patent-draft-review --agent codex --copy
```

**WorkBuddy**　[打开专利审稿技能](https://www.workbuddy.cn/share/asset?shareCode=jtohFwwevZecQASf8oE3B6&sig=U4wRdfvbRACI8WNf) · [查看导入说明](https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Skills-Market)。分享页独立更新。

**其他支持 Agent Skills 的助手**　按助手的安装说明导入本仓库完整的 [`patent-draft-review/`](patent-draft-review/) 目录（当前源码 v0.7.5），或[下载 GitHub 历史通用安装包 v0.7.0](https://github.com/KrisMiao97/patent-review-kit/releases/download/v0.7.0/patent-draft-review-v0.7.0.zip)。

审自己的稿件时，请提供待审文件、稿件版本、法域和程序阶段，有附图、对比文献时一并提供。生成 HTML 报告需要 Python 3.10 或更新版本。[版本记录](CHANGELOG.md)

## 从记录生成示例报告

在仓库根目录运行以下命令，用预置审稿记录生成示例 HTML。生成器只需 Python 3.10+ 和标准库。

```sh
python patent-draft-review/scripts/render_review.py patent-draft-review/examples/seedling-box/review.json --output demo-local.html
```

当前源码版本为 v0.7.5。Word 依赖见 [requirements.txt](requirements.txt)，PDF 支持和报告字段见[模板数据说明](patent-draft-review/references/template-schema.md)。

<details>
<summary>在本地构建 WorkBuddy 安装包</summary>

在仓库根目录运行。命令会检查包内文档引用及脚本路径。

```sh
python tools/package_workbuddy.py downloads/patent-draft-review-workbuddy-v0.7.5.zip
```

</details>
