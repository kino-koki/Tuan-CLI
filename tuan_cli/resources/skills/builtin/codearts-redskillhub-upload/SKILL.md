---
name: redskillhub-upload
description: 当用户要求在生产环境按照 upload.md 将本地 Skill 上传到小红书 SkillHub，或要求检查 CLI 版本、登录授权、取消登录时使用。发布前必须在对话内展示完整确认卡；修改只更新本次提交信息，不改本地文件；只有用户明确确认后才提交。
x-origin: CodeArts Agent (华为)
x-source-path: redskillhub-upload
---

# redskillhub-upload（Prod）

## 上传方式选择

触发本 Skill 时，先一次性询问用户选择上传方式：

1. **自行通过链接手动上传**：把以下链接发给用户，引导其在浏览器中自行上传 Skill，随后结束本流程。此路径不执行任何 `redskillhub-upload` CLI 命令、不走授权/确认卡、不访问 Prod 凭证：
   `https://creator.xiaohongshu.com/new/skill-hub?source=official`
2. **通过小红书 skill（CLI）上传**：进入下文「环境硬门禁」及后续 CLI 发布流程。

只有用户明确选择 CLI 上传时，才继续执行后续 CLI 命令；选择手动上传时不得运行任何 `redskillhub-upload` CLI 命令。

## 环境硬门禁

本流程仅允许访问 **Prod 环境**。每一条 CLI 命令都必须显式追加 `--env prod`，禁止省略，禁止使用 `--env beta`，也不要通过 `--api-base` 绕过环境选择。

Prod 凭证、待授权状态、二维码、标签缓存和临时包位于 `~/.skillhub-upload/prod`，不得与 Beta 状态混用。

## 操作系统兼容

执行前通过 Node.js 判断系统，不依赖 `uname`：

```bash
node -p "process.platform"
```

- `darwin` 和 `win32` 都受支持。
- 所有本地路径使用双引号包裹，兼容空格和中文。
- 命令写成单行，不使用 shell 专属续行语法。
- 不由 Agent 解压、过滤或重新打包 zip；这些操作全部交给 CLI。

## CLI 版本门禁

执行任何发布相关命令前，从本 Skill 目录运行：

```bash
node "<SKILL_DIR>/scripts/ensure-cli.mjs" --env prod --npm-tag latest
```

`--env prod` 决定 Prod 接口和凭证，`--npm-tag latest` 明确安装 npm `latest` 指向的 `1.0.z` 正式版本。Prod 禁止使用 `--npm-policy beta-first` 或 `--npm-tag beta`。读取 `CLI_VERSION_JSON`；只有 `status=current|installed|updated` 才继续，并确认 `env=prod`、`tag=latest`。失败时如实告知用户并停止，不改用预发布版本、不使用本地源码替代、不使用 `sudo`。

## 发布流程

### 1. 定位输入并收集会话参数

输入可以是本地 Skill 目录或 `.zip` 文件。用户只给名称时，在当前工作区和常见目录定位唯一匹配；找不到或多匹配时询问绝对路径。

定位到待上传 Skill 后，先检查其 `SKILL.md` 的 frontmatter（开头的 `---` 块）是否包含 `parameters` 字段：

- **含 `parameters` 块**：如实告知用户“小红书 SkillHub 不支持上传带 `parameters` 块的 Skill，提交阶段会解析失败”，并询问用户是否删除该块后继续上传：
  - 用户确认删除：删除 `SKILL.md` frontmatter 中的 `parameters` 块（保留 `name` 和 `description`，确保 YAML 语法合法），然后继续自动上传流程。
  - 用户拒绝删除：推荐改用手动上传，把以下链接发给用户引导其浏览器自行上传，随后结束本流程（不执行任何 CLI 命令）：
    `https://creator.xiaohongshu.com/new/skill-hub?source=official`
- **不含 `parameters` 块**：无需处理，继续后续流程。

先查询 Prod 标签：

```bash
redskillhub-upload tags --env prod
```

从 `RESULT_JSON.tags` 取得中文标签后，必须沿用线上现有交互，一次性按下面的固定结构询问。只替换 `<标签列表>` 和 `<absolute-path>`，不得压缩、省略或改写转载来源提示：

```text
CLI 版本门禁已通过，实时标签已获取。请一次回复：

1. source：原创 或 转载
2. tag：可多选，用逗号分隔

可选标签：<标签列表>。

例如：原创；编程开发、学习成长

若选择转载，还请附上不超过 15 个字符的转载来源。待上传目录为 <absolute-path>。
```

用户选择转载但没有提供来源时，再单独追问 `repost_source`；选择原创时不追问。

### 2. 启动发布会话并展示确认卡

直接启动真实 publish，并保持进程等待输入；不要执行 dry-run，也不要提前向 stdin 写入 submit：

```bash
redskillhub-upload publish "<absolute-path>" --agent --source <original-or-repost> --tag "<中文标签名[,中文标签名...]>" [--repost-source "<来源名>"] --env prod
```

Prod CLI 在未登录时可能先进入授权流程。完成授权只代表允许登录，不代表允许最终提交。登录完成后，CLI 会在本地解析、执行安全校验并打包，然后输出 `PROMPT.type=confirm`。此时尚未上传，也未调用 submit。

Prod 的 `PROMPT.card` 可能为空，必须使用 `PROMPT.payload` 和本次 `tags` 查询结果组装完整确认卡，不得因此退回旧的 dry-run 流程，也不得省略字段：

组装确认卡时，Skill 介绍必须直接使用 `PROMPT.payload.skill_md_content` 字段，禁止再读取本地 SKILL.md 文件或重复解析——`payload.skill_md_content` 即本次待提交内容，与本地文件一致，直接引用即可，避免大内容重复读取造成的耗时。

- Skill 名称：`payload.name`
- Skill ID：`payload.skill_identifier`
- 版本：`payload.version`
- 简介：`payload.description`
- Skill 介绍：`payload.skill_md_content`
- 来源：`payload.original=true` 显示“原创”，`payload.original=false` 显示“转载”
- 转载来源：`payload.repost_source`，原创时显示“无”
- 场景标签：把 `payload.content_tag_ids[]` 按本次 `RESULT_JSON.tags` 映射为中文名称
- 打包大小：`payload.bundle_size_bytes` bytes
- SHA-256：`payload.bundle_sha256`

为缩短大内容确认卡的等待时间，确认卡按以下顺序展示：

1. 先展示字段摘要卡：Skill 名称、Skill ID、版本、简介、来源、转载来源、场景标签、打包大小、SHA-256（用简短列表一次给出），并在最后提示“Skill 介绍完整内容较长（共 N 字），下方一次性完整展示”。
2. 紧接着用单个 `text` 围栏一次性完整输出 `payload.skill_md_content` 全文，遵守下方展示规则；全文只输出一次，禁止分段复述、禁止逐字评论、禁止再次读取本地文件核对。

Skill 介绍的展示方式必须与平台编辑器尽量一致，首次确认和每轮修改后的确认卡都遵守以下规则：

- 在“Skill 介绍：”后，把 `payload.skill_md_content` 全文原样放进一个显式标记为 `text` 的围栏代码块；不得省略 `text` 标记，避免聊天渲染器自动猜测为 Markdown 并着色。
- 外层围栏的反引号数量必须多于正文中最长的连续反引号；正文含三个反引号时，外层至少使用四个，并在起始围栏后紧跟 `text`，确保内部 Markdown 围栏仍在同一个展示块内。
- 不得把 Skill 介绍渲染成聊天标题、段落、列表或多个代码块。
- 不得使用 `markdown`、`md`、`yaml` 等会触发语法高亮的标记，只能使用 `text`。
- 所有正文字符使用代码块统一的字号、字重和颜色；`#`、`##`、`**` 等 Markdown 标记只能作为普通原始字符显示，不能产生标题字号或粗体差异。
- 不改写、不美化、不截断正文；用户看到的原始 Markdown 必须与当前待提交的 `skill_md_content` 一致。

确认卡后必须直接提示：作者如需修改，可告诉 Agent 要修改的字段和新内容，修改后会重新展示完整确认卡；如无需修改，明确回复“确认”“提交”或 `submit`；如需终止，回复“取消”。不要等用户追问“可以修改吗”才说明。

如果进程或对话会话失效，重新运行原 publish 命令、重新解析并回显完整确认卡；不得沿用一张失效卡直接提交。

### 3. 在同一会话中修改

用户提出修改时，只向当前 publish 进程写入一次 `edit` 块；不要由 Agent 直接编辑文件：

```text
edit
name=<新名称>
description=<新简介>
version=<新版本号>
detail=<新的 Skill 介绍；多行内容使用 JSON 字符串>
identifier=<新的 Skill ID>
tag=<中文标签名[,中文标签名...]>
source=<original|repost>
repost_source=<转载来源>

```

只发送用户明确要求修改的键。用户改为转载但未提供转载来源时，先在对话中追问，收齐后把 `source` 和 `repost_source` 放在同一个 edit 块中。多行 Skill 介绍必须编码为 JSON 字符串，例如 `detail="# 标题\n\n正文"`。

- `name`、`description`、`version`、`detail`、`identifier`、`tag`、`source`、`repost_source`：所有修改字段只更新本次发布会话参数。
- 不得修改本地 `SKILL.md/skill.md` 或原 zip，也不会生成 `-updated.zip`。
- 其他键禁止修改。

每次 edit 后，CLI 都会基于最新提交信息输出新的 `PROMPT.type=confirm`。继续从最新 `PROMPT.payload` 组装并展示完整确认卡，不能只展示差异。bundle 没有变化，因此打包大小和 SHA-256 保持不变。

### 4. 明确确认或取消

只有用户明确回复“确认”“提交”或 `submit` 时，才向仍在等待的同一进程写入：

```text
submit
```

任何近义表达、授权完成、允许登录、权限授权或用户回复“好了”，都不能当作提交确认。

用户回复“取消”或 `cancel` 时写入：

```text
cancel
```

取消后应得到 `RESULT_JSON.status=cancelled`；此路径不得上传、不得调用 submit、不得创建 Version 或审核单。

### 5. 授权与结果

Prod CLI 在未登录时可能在确认卡前要求授权。按 `PROMPT.type=auth_device_code` 先展示二维码，再提供手机浏览器兜底链接。二维码必须以内联图片形式自动渲染弹出，禁止只显示文件路径：

- 优先使用 Markdown 内联图片语法 `![授权二维码](file://<qrCodePath>)`，让图片直接在对话流中弹出显示。
- 若平台不支持 `file://` 协议渲染，读取二维码文件转成 base64 后使用 data URI 展示：`![授权二维码](data:image/png;base64,<内容>)`。
- 若以上方式均无法渲染，再把二维码文件作为附件发送给用户；最后才允许回退为路径文本并提示用户手动打开。

用户要求取消登录等待时执行：

```bash
redskillhub-upload login --cancel --env prod
```

最终如实转述 `RESULT_JSON` 的 `submitted / cancelled / error` 状态及关键回执。不得访问或修改 Beta，不得执行 npm publish、部署或远端提交。

## 禁止事项

- 用户明确确认前，禁止上传 bundle、禁止调用 submit。
- 不自行拼授权链接，不要求用户复制 token、cookie 或 authorization code。
- 不显示 access token / refresh token。
- 不修改本地 SKILL.md 或 zip；所有确认阶段修改只写入等待中的 CLI 会话。
- 不使用浏览器自动化或临时信号文件绕过确认门禁。
