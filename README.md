# 卷宗审查工作台 · 法律文书与证据审查

在法律案件的卷宗复核中，审查人可以导入 PDF、Word 或卷宗 JSON，核定案由，再将材料摘录关联到待证事实。复核时可以从摘录返回原文位置，修订引文、调整证据归属，并导出 Word 或 PDF 报告。

This Chinese-language legal document review workbench links evidence excerpts to their sources. Reviewers can check a quotation against the original case file before exporting a report.

## 一份材料如何进入报告

| 阶段 | 做什么 | 源码入口 |
| --- | --- | --- |
| 导入与定位 | 识别 PDF、DOCX、DOC 和卷宗 JSON。PDF 优先提取文字层，对图像区域使用本机 OCR，保留原页、行框与识别置信度。Word 按文档结构定位。 | [文档导入](卷宗审查/document_import.py) · [PDF 导入](卷宗审查/pdf_import.py) |
| 案由与计划 | 从材料目录和任务目标编排读卷计划。案由经核定后，民间借贷走证据流水线，刑事诈骗走诈骗专项，其他已核定案由走通用流程。 | [计划编排](第一层准确性评测/planning.py) · [案由路由](后台技能版/case_router.py) |
| 摘录与审查 | 按材料分块取出引文，关联字段、来源、主体和待证事实。不同路径使用各自的规则和校验脚本，保留待核项。 | [摘录台账](卷宗审查/layer2.py) · [借贷](后台技能版/ordered_review.py) · [诈骗](后台技能版/fraud_audit.py) · [通用](后台技能版/meta_review.py) |
| 看板与报告 | 将证据与争点对应，记录人工修正、卡片移动及复核决定。保存案件快照和版本，从当前版本生成报告。 | [证据看板](卷宗审查/layer3.py) · [报告结构](卷宗审查/layer4.py) · [导出](卷宗审查/report_export.py) |

界面使用 HTML、CSS 和 JavaScript。FastAPI 通过 Uvicorn 提供本机页面和业务 API，SQLite 在当前用户的数据目录保存案件快照。默认数据库位于 `%LOCALAPPDATA%\LegalDossierReview\cases.sqlite3`，可用 `LEGAL_REVIEW_DB` 指定其他路径。[前端](卷宗审查/web) · [API](卷宗审查/api.py) · [案件存储](卷宗审查/case_store.py)

## 所用模型

| 用途 | 源码中的配置 | 运行位置 |
| --- | --- | --- |
| 案由建议、读卷规划、证据摘录、语义比对 | 聊天补全请求使用固定模型标识 `deepseek-flash`，目标为 `api.deepseek.com/chat/completions`。模型供应商对该标识的实际版本映射和当前可用性须以接入账户为准。 | DeepSeek 云端。调用时会发送对应步骤所需的目录、材料片段或摘录。 |
| 扫描文字识别 | RapidOCR 通过 ONNX Runtime 在 CPU 上运行。原发行包的资源为中文 PP-OCRv4 检测与识别模型，以及移动端方向分类模型。 | 本机，延迟加载。 |
| 印章区域与文字识别 | PaddleOCR 的 `SealRecognition` 使用 `PP-DocLayout-S`、`PP-OCRv4_mobile_seal_det` 和 `PP-OCRv4_mobile_rec`。 | 单独的本机印章运行环境，需另备模型和依赖。 |

模型适配器负责请求、重试和解析。审查层校验格式、引文与上下文，低置信度内容保留待核标记。[语言模型配置](卷宗审查/settings.py) · [模型输出处理](卷宗审查/model_hooks.py) · [本地 OCR](卷宗审查/local_ocr.py) · [印章识别](卷宗审查/seal_worker.py)

## 13 项 Skill

| 适用阶段 | Skill | 作用 |
| --- | --- | --- |
| 规划与读卷 | [legal-task-planner](第一层准确性评测/legal-task-planner/SKILL.md) · [dossier-overview](第一层准确性评测/dossier-overview/SKILL.md) | 编制任务计划，按计划摘录人物、时间、行为、金额及位置。 |
| 民间借贷 | [evidence-pipeline](后台技能版/evidence-pipeline/SKILL.md) · [evidence-audit-pipeline](后台技能版/evidence-audit-pipeline/SKILL.md) | 编排各阶段，建立材料索引并核对覆盖和引用。 |
| 民间借贷 | [evidence-issue-map](后台技能版/evidence-issue-map/SKILL.md) · [evidence-mapping-l3](后台技能版/evidence-mapping-l3/SKILL.md) · [evidence-disposition](后台技能版/evidence-disposition/SKILL.md) | 对齐双方命题，映射要件与证据，将缺口整理为程序动作、风险记录或无需处理事项。 |
| 刑事诈骗 | [fraud-extract](后台技能版/刑事诈骗模块/skills/fraud-extract/SKILL.md) · [fraud-check](后台技能版/刑事诈骗模块/skills/fraud-check/SKILL.md) | 从卷内取出材料，核对局部来源。 |
| 刑事诈骗 | [fraud-map](后台技能版/刑事诈骗模块/skills/fraud-map/SKILL.md) · [fraud-compare](后台技能版/刑事诈骗模块/skills/fraud-compare/SKILL.md) · [fraud-action](后台技能版/刑事诈骗模块/skills/fraud-action/SKILL.md) | 将证据挂到要件节点，比较支持与反驳材料，对未解决事项给出处置建议。 |
| 通用案由 | [legal-meta-skill](后台技能版/legal-meta-skill/SKILL.md) | 为通用审查提供能力框架和规则。CSlawyer 项目随附 Apache-2.0 许可与署名。[许可](后台技能版/legal-meta-skill/LICENSE) · [NOTICE](后台技能版/legal-meta-skill/NOTICE) |

原发行包为 `legal-meta-skill` 选配了三份参考资料。工作台的通用审查会读取其中的能力模型和核心规则。独立使用这项 Skill 时，其说明还引用了 12 项原包未附的模板和扩展参考，完整资料可查 [上游项目主页](https://chenshi.ai)。

## 设计取舍

- **先定位，再提取。** 导入阶段记录文档及来源位置，后续摘录、映射和人工修订可沿同一引用返回材料。资料不足、识别不清或主体关系未核定时可以保留待核状态。
- **按案由选择规则。** 三条路由复用导入、模型接口、案件存储和看板。诈骗模块在各要件节点比较正反材料，民间借贷模块处理资金、主体、争议和处置之间的关系。
- **保留人的修改。** 卡片调整可直接更新看板和报告，已有复核决定保留依据版本。相关证据变更后，工作台可以标记需要重新核对的决定。[审查工作流](卷宗审查/workflow.py)

## 在 Windows 上启动

1. 安装 Windows x64 版 Python 3.12，并启用 Python 启动器 `py` 或将 Python 加入 PATH。
2. 双击根目录的 `启动工作台.cmd`。启动器会建立项目虚拟环境，并按 `requirements.txt` 安装依赖。首次安装需要访问 Python 软件包源。
3. 如需模型功能，在启动器的隐藏输入提示中填写自己的 DeepSeek API Key。Windows 会使用当前账户的 DPAPI 加密保存它，也可以在启动前设置环境变量 `DEEPSEEK_API_KEY`。直接回车可先浏览界面。
4. 打开终端显示的本机网址。默认端口为 8000，端口已占用时会改用其他可用端口。保持终端运行，按 Ctrl+C 退出。

PDF 导出依赖可用的 Edge、Chrome 或 Chromium。旧版 Word 导入随附纯 Python 的 `doc-text 0.1.0`，其固定上游提交、校验值和来源列在 [组件说明](vendor/来源.txt) 中。印章识别另需对应的 PaddleOCR/PaddlePaddle 环境和三份模型；可通过 `LEGAL_SEAL_RUNTIME` 指定准备好的运行目录。[印章环境准备脚本](准备印章运行环境.py)

## 源码范围

本仓库整理自 Windows x64 发行包里的项目源码，包含前后端、13 项 Skill、程序校验器和虚构的界面演示。共享额度凭据、案件报告、历史回归样本、模型权重及便携运行环境均已排除。历史案例登记保留为空表，新卷宗仍可按原有流程核对。法律审查结果和识别文字需要结合原件复核。
