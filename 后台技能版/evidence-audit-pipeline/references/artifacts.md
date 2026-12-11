# 产物与留痕规范

## 一、一次运行 = 一个目录

```
runs/2026-12-02T1630_案例三/
```

命名：`<YYYY-MM-DDTHHMM>_<案件标识>`。**时间在前**，按名字排序就是按时间排序。

不许复用一个目录跑两次。要重跑，新开一个。

---

## 二、目录内容

```
00_manifest.json          这次跑的全部参数
01_raw/fulltext.md        卷宗全文（<!-- Page N --> 切页）
01b_index.json            文书结构索引（段号/页码/首部落款/角色名册）
02_frame.md               抽取框架
03_table_external.json    表一
04_table_rule.json        表二
05_alignment.json         表三
06_facts.json             事实层
07_audit.json             审查层
08_derived.json           派生层
09_checks/refs.json       出处校验结果
09_checks/coverage.json   覆盖校验结果
09_checks/quotes.json     引证校验结果
09_checks/field_guide.json 字段索引自检结果
10_report.md              总报告（给复核人和给读者各一段）
11_字段对照说明.md        字段与卷宗的对照（给不熟悉代码的读者）
11_summary.md             本案速查（程序生成，填 11 号时对照用）
```

**最后两件是同一份东西的两种用法。** 11 号是给人读的成品；11_summary 是它的原料——程序从三层 JSON 里把"本案实际值"捞出来列成表，填模板时对着抄，避免手抄数字出错。**11_summary 不进正式交付，保留是为了让 11 号的每个数字都能追回某一格。**

---

## 三、`00_manifest.json`

一次运行的身份证。

```jsonc
{
  "run_id": "2026-12-02T1630_案例三",
  "case": "虚构演示案",
  "source_file": {"path": "inputs/演示材料.pdf", "sha256": "示例指纹", "pages": 2},
  "rule_version": "L1-R1",
  "schema_version": "facts-v1 / audit-v1",
  "mode": "审查",
  "modes": {
    "step0": "program", "step1": "program+model", "step2": "model",
    "step3": "program", "step4": "program+model", "step5": "model",
    "step6": "program+model", "step7": "program", "step8": "program"
  },
  "started_at": "2026-12-02T16:30:00+08:00",
  "finished_at": null,
  "status": "running",          // running | passed | failed_checks | aborted
  "notes": []
}
```

**`modes` 这一栏不是装饰。** 它写清每一步是程序还是模型干的，复核者据此判断哪一步可以被复算、哪一步只能被复核。

---

## 四、每个 JSON 文件的 `_meta`

```jsonc
"_meta": {
  "step": "03",
  "producer": "model",           // program | model | human
  "created_at": "2026-12-02T16:40:12+08:00",
  "inputs": [
    {"path": "02_frame.md", "sha256": "a3f9…"},
    {"path": "01_raw/fulltext.md", "sha256": "b7c2…"}
  ],
  "rule_version": "L1-R1",
  "prev_version": null           // 上一版同名文件的 sha256，首版为 null
}
```

**`inputs.sha256` 是留痕的核心。**

- 时间戳只能证明"什么时候写的"
- 哈希能证明"依据哪一版写的"

上游改一个字，下游的 `inputs.sha256` 就对不上，程序立刻能报"这份产出基于旧输入，需要重跑"。这叫血缘（lineage）。

**校验方法**（`init_run.py --verify <run目录>`）：

1. 逐个文件算 sha256
2. 与下游 `_meta.inputs` 里记的比
3. 对不上 → 报 `stale_artifact`，指出哪个文件的上游变了

---

## 五、`10_report.md` 的结构

**给复核人和给读者分开写。** 混在一起，两边都读不到想看的。

```markdown
# 案件名 · 审查报告（run 2026-12-02T1630）

## 0. 校验状态
- 出处校验：通过 18/20，失败 2（见 09_checks/refs.json）
- 覆盖校验：应查 36，已查 31，覆盖率 86.1%，漏 5

> 本次运行未通过校验，以下结论仅供参考。（未通过时必须写这句）

## 1. 给复核人：过程
- 表一对位结果：A 12 / B-noise 4 / B-rule_gap 2 / C-audit 5 / C-need 1
- 未决事项 3 条（同一性 2、日期 1）
- 闸门：G7 未审

## 2. 给读者：事实
- 借贷笔次、交付、还款（每条带出处）

## 3. 缺口
- 要补的证据、要补的规则

## 4. 不许出现的内容
- 胜诉率、"应偿还X元"、"本院予以支持"
```

---

## 六、留痕的三条规矩

```
1. 不许覆盖已完成的 run —— 要改就新开一次，两次都在，对比即证据
2. 不许手改中间文件 —— 中间文件是过程证物，改了就不是证物了
3. 不许跳过文件直接作答 —— 任何结论必须能追到 06_facts.json 的某一格
```

第 2 条最容易被违反，也最伤：**一旦允许改中间文件，"可核查"就变成了"可修饰"。**

---

## 七、当前阶段的实际做法

模型在对话里跑时，产物由助手写入磁盘，`_meta.producer` 如实标 `model`。

接 API 之后，`producer` 不变，只是把"对话里做"换成"脚本调"。**其余各步的产物格式一行不用改。**

这一点很重要：**格式先定死，换执行引擎不影响证物链。**
