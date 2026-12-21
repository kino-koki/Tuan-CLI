---
description: Show ZCode Sites usage and plan limits.
skills: site-deploy
x-origin: ZCode (智谱AI)
x-source-path: zcode-site-plugin/commands/site-usage.md
---

Use the `site-deploy` skill for this request:

$ARGUMENTS

Run `zcode-site usage` and show traffic, requests and storage against the plan limits for the current period. If `canDeploy` is false, explain `exceededReasons`: new deployments are paused until the next period, and upgrading the ZCode plan raises the limits.
