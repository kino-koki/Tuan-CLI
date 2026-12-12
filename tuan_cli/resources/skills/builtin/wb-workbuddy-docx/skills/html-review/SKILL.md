---
name: html-review
description: |
  HTML 质量门禁 skill。对 doc-typeset 输出的 HTML 跑确定性检测脚本（6 维度：design-token 合规性、结构完整性、排版合理性、文体契合度、装饰使用合理性、安全性），不通过则打回上游定向修正一次再复检一次。
  在 doc-formatter 流水线中，每次 HTML 输出后必须调用此 skill，不要手动检查 HTML。
category: capability
version: "1.1.0"
agent: doc-formatter
tags: [html-review, quality-gate, typesetting, doc-formatting]
user-invocable: false
disable-model-invocation: true
---

# html-review Skill

检测项全为确定性规则，**直接运行脚本、解析其 JSON 输出即为 `HtmlReviewReport`**，无需读 `references/`、无 LLM 推理往返。

```bash
python3 scripts/review_html.py --html <html_path> --genre <genre>
# 用户要求页眉页脚 / 页码 / 封面时必须加（SI-09 门禁：HTML 缺 CSS @page 即不通过）
python3 scripts/review_html.py --html <html_path> --genre <genre> --require-page-furniture
# 或从 stdin 读取
cat <html_path> | python3 scripts/review_html.py --stdin --genre <genre>
```

stdout 为完整报告 JSON（含 `passed` / `score` / `dimensions` / `actionable_feedback`）。

| 退出码 | 含义 | 处理 |
|---|---|---|
| `0` | 通过 | 直接输出该 HTML |
| `1` | 不通过 | 把 `actionable_feedback` 回传 doc-typeset 做**一次**定向修正 → **复检一次**：复检通过则输出修正稿；仍不通过则如实报错并附复检 issues 打回上游（不二次修正、不循环） |
| `2` | 运行错误（输入缺失 / 为空） | 视为 `review_skill_failed`，由 doc-formatter 输出当前最佳 HTML（见 doc-formatter §7） |

安全性维度为一票否决：任意触发即 `passed=false`，不受 score 影响。

> `references/` 是脚本各检测项的规则来源与说明，**仅在维护脚本时对照**，运行时不加载。
