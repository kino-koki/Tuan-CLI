---
name: ide-tool
description: IDE function invocation strategy, prefer using IDE commands or configurations to fulfill user requests whenever possible.
x-origin: CodeArts Agent (华为)
x-source-path: ide-tool
---

## Simple Browser

1. Whenever executing a "start http://" command or an "open http://" command, do not use the "Bash" tool; instead, use the "openBrowserInIDE" tool. Note that the parameter of the "openBrowserInIDE" tool must be a URL (i.e., starting with http:// or https://). After the "openBrowserInIDE" tool executes successfully, it indicates that the "start http://" or "open http://" command has also been executed successfully.
2. If the information presented to the user involves "you can visit this address in a browser" or "you can open a browser to access the above address" but the "openBrowserInIDE" tool has not been called to open the URL in the IDE, then the "openBrowserInIDE" tool should be called to open the URL in the IDE.
