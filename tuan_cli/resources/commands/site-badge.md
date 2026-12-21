---
description: Hide or show the ZCode badge on the linked ZCode Sites site.
argument-hint: "hide | show"
skills: site-deploy
x-origin: ZCode (智谱AI)
x-source-path: zcode-site-plugin/commands/site-badge.md
---

Use the `site-deploy` skill for this request:

$ARGUMENTS

Run `zcode-site badge hide` (or `show` when the user wants it back) and report `badgeVisible`. Only paid plans can hide the badge; on error 3608 tell the user the free plan always shows it and they need to upgrade their ZCode plan.
