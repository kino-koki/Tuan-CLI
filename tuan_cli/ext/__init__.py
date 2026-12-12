"""ext —— 纯 Python 外部能力引擎层。

本包把「缺了第三方库也能跑」的自研引擎集中在此, 与核心内核通过统一的
JSONL IPC 协议对接 (IPC 入口见 ``safety_score.SafetyEngine.run``)。
各 ``*_engine.py`` 是对常用三方库的 stdlib 等价实现, 目标是「进程内屏蔽
该三方包后功能仍完整可用」, 从而让 pyproject 里的核心依赖保持诚实语义。

安全子系统 (本项目核心差异点) 也落在本包, 由 ``safety_engine.py`` 作门面
转发到三个拆分模块, 作为单一事实来源供 ``tools/shell.py`` / ``tools/code.py`` /
``core/command_guard`` 共用:

- ``safety_normalize`` —— 命令文本归一化与混淆还原 (unicode confusables /
  base64/hex / ``bash -c`` / ``eval`` / ``find -exec`` 递归解包);
- ``safety_redline``   —— 危险红线与模式库 (none→critical 分级判定);
- ``safety_score``     —— ``SafetyEngine`` 门面 + IPC 入口。

其它关键模块: ``security_gate`` (统一 fail-closed 安全闸门)、``sandbox`` /
``script_isolation`` (分层执行域)、``write_scan`` (写入内容扫描)、
``crypto_engine`` (PBKDF2+CTR+HMAC 纯 Python 构造, 属 cryptography 的
非等价降级)、``rules_engine`` (YAML 策略)、``extension_registry`` /
``registry`` (热插拔扩展注册)。
"""
