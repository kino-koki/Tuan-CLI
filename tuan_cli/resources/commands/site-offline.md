---
description: Take the linked ZCode Sites site offline.
argument-hint: "[site id]"
skills: site-deploy
x-origin: ZCode (智谱AI)
x-source-path: zcode-site-plugin/commands/site-offline.md
---

Use the `site-deploy` skill for this request:

$ARGUMENTS

Confirm with the user which site will go offline (name and URL from `zcode-site status`), then run `zcode-site offline` (with `--site <id>` if the arguments name a site). Visitors see an offline page; the domain and deployment records are kept and `/site-online` brings it back.
