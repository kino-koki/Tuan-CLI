"""深度融入第五轮 - Coze Windows 受限令牌 + Job-Object 沙箱 FFI (参考 main.js koffi)。

能力参考: ``.decompiler/src/coze/main/main.js`` L33668-L33830:
- koffi 结构: TRAE_SID_AND_ATTRIBUTES / TRAE_TRUSTEE_W / TRAE_EXPLICIT_ACCESS_W
- kernel32: CreateJobObjectW / AssignProcessToJobObject / SetInformationJobObject /
  OpenProcess / TerminateJobObject
- advapi32: CreateRestrictedToken / SetEntriesInAclW / ConvertStringSidToSidW
- SECURITY_ATTRIBUTES / JOBOBJECT_EXTENDED_LIMIT_INFORMATION / JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE

能力面 (纯目录/结构签名, 可离线; 实际调用需 Win32 权限):
1. **koffi 结构面**: TRAE_SID_AND_ATTRIBUTES {Sid, Attributes} /
   TRAE_TRUSTEE_W {pMultipleTrustee, MultipleTrusteeOperation, TrusteeForm,
   TrusteeType, ptstrName} / TRAE_EXPLICIT_ACCESS_W {grfAccessPermissions,
   grfAccessMode, grfInheritance, Trustee}。
2. **Win32 API 面**: CreateRestrictedToken (受限令牌, SID 列表 + 权限) /
   SetEntriesInAclW (显式 ACE → DACL) / ConvertStringSidToSidW (SID 转换) /
   CreateJobObjectW / AssignProcessToJobObject / SetInformationJobObject /
   OpenProcess (PROCESS_SET_QUOTA|PROCESS_TERMINATE|PROCESS_QUERY_INFORMATION) /
   TerminateJobObject (JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE)。
3. **受限令牌参数**: LUID (SeDenyNetworkLogonRight 等) / SE_GROUP / SID 类型
   (TRAE_SID_AND_ATTRIBUTES 数组) / 权限集 (DELETE|READ_CONTROL|WRITE_DAC|...)。

工具: ``coze_sandbox_ffi_catalog`` / ``coze_sandbox_ffi_struct`` /
``coze_sandbox_ffi_restricted_token`` / ``coze_sandbox_ffi_job_object``。
"""

from __future__ import annotations

import json

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

# 参考 main.js L33668-L33830 koffi 结构
_STRUCTS = {
    "TRAE_SID_AND_ATTRIBUTES": ["Sid (void*)", "Attributes (uint32)"],
    "TRAE_TRUSTEE_W": ["pMultipleTrustee (void*)", "MultipleTrusteeOperation (int32)",
                       "TrusteeForm (int32)", "TrusteeType (int32)",
                       "ptstrName (wchar_t*)"],
    "TRAE_EXPLICIT_ACCESS_W": ["grfAccessPermissions (uint32)",
                               "grfAccessMode (int32)", "grfInheritance (int32)",
                               "Trustee (TRAE_TRUSTEE_W)"],
}

# 参考 Win32 API 面
_WIN32 = {
    "kernel32": {
        "CreateJobObjectW": "CreateJobObjectW(lpJobAttributes, lpName) → HANDLE",
        "AssignProcessToJobObject": "AssignProcessToJobObject(hJob, hProcess) → BOOL",
        "SetInformationJobObject": ("SetInformationJobObject(hJob, "
                                    "JobObjectExtendedLimitInformation, info, size) → BOOL"),
        "OpenProcess": "OpenProcess(dwDesiredAccess, bInheritHandle, dwProcessId) → HANDLE",
        "TerminateJobObject": "TerminateJobObject(hJob, uExitCode) → BOOL",
    },
    "advapi32": {
        "CreateRestrictedToken": ("CreateRestrictedToken(ExistingToken, Flags, "
                                  "DisableSidCount, SidsToDisable, DeletePrivilegeCount, "
                                  "PrivilegesToDelete, RestrictedSidCount, "
                                  "SidsToRestrict, phNewToken) → BOOL"),
        "SetEntriesInAclW": ("SetEntriesInAclW(CountOfExplicitEntries, ListOfExplicitEntries, "
                             "OldAcl, NewAcl) → DWORD"),
        "ConvertStringSidToSidW": "ConvertStringSidToSidW(StringSid, Sid) → BOOL",
    },
}

# 参考 Job-Object 限制 (JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE)
_JOB_OBJECT = {
    "JOB_OBJECT_EXTENDED_LIMIT_INFORMATION": ["BasicLimitInformation (JOBOBJECT_BASIC_LIMIT)",
                                              "IoInfo", "ProcessMemoryLimit", "JobMemoryLimit",
                                              "PeakProcessMemoryUsed", "PeakJobMemoryUsed"],
    "JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE": 0x2000,
    "JOB_OBJECT_LIMIT_ACTIVE_PROCESS": 0x8,
    "JOB_OBJECT_LIMIT_PROCESS_MEMORY": 0x100,
    "JOB_OBJECT_LIMIT_JOB_MEMORY": 0x200,
    "JobObjectExtendedLimitInformation": 9,
}

# 参考受限令牌参数 (SeDenyNetworkLogonRight 等)
_RESTRICTED_TOKEN = {
    "flags": {"DISABLE_MAX_PRIVILEGE": 0x1, "SANDBOX_INERT": 0x2},
    "SID_AND_ATTRIBUTES": ["S-1-5-32-544 (Admin)", "S-1-5-18 (SYSTEM)"],
    "privileges": ["SeDenyNetworkLogonRight", "SeDenyInteractiveLogonRight",
                   "SeDenyRemoteInteractiveLogonRight", "SeDenyServiceLogonRight"],
    "access_permissions": ["DELETE", "READ_CONTROL", "WRITE_DAC", "WRITE_OWNER",
                           "SYNCHRONIZE", "GENERIC_READ", "GENERIC_WRITE",
                           "GENERIC_EXECUTE", "MAXIMUM_ALLOWED"],
    "trustee_form": ["TRUSTEE_IS_SID", "TRUSTEE_IS_NAME", "TRUSTEE_IS_WELL_KNOWN_GROUP"],
    "trustee_type": ["TRUSTEE_IS_USER", "TRUSTEE_IS_GROUP", "TRUSTEE_IS_UNKNOWN"],
}


def coze_sandbox_ffi_catalog(ctx: ToolContext) -> str:
    """Coze Windows 沙箱 FFI 目录 (参考 main.js koffi: 受限令牌 + Job-Object)。"""
    return json.dumps({
        "structs": _STRUCTS,
        "win32": _WIN32,
        "job_object": _JOB_OBJECT,
        "restricted_token": _RESTRICTED_TOKEN,
        "binding": "koffi (main.js L33668-L33830)",
        "sandbox_type": "Windows restricted token + Job-Object (KILL_ON_JOB_CLOSE)",
    }, ensure_ascii=False, indent=2)


def coze_sandbox_ffi_struct(ctx: ToolContext, name: str = "") -> str:
    """查询 koffi 结构签名 (参考 TRAE_* 结构)。"""
    name = (name or "").strip()
    if not name:
        return json.dumps(_STRUCTS, ensure_ascii=False, indent=2)
    if name not in _STRUCTS:
        return f"[错误] 未知结构 '{name}' ({', '.join(_STRUCTS)})。"
    return json.dumps({"name": name, "fields": _STRUCTS[name]},
                      ensure_ascii=False, indent=2)


def coze_sandbox_ffi_restricted_token(ctx: ToolContext) -> str:
    """受限令牌参数面 (参考 SID/权限/Trustee 枚举)。"""
    return json.dumps(_RESTRICTED_TOKEN, ensure_ascii=False, indent=2)


def coze_sandbox_ffi_job_object(ctx: ToolContext) -> str:
    """Job-Object 限制参数面 (参考 JOB_OBJECT_LIMIT_* 常量)。"""
    return json.dumps(_JOB_OBJECT, ensure_ascii=False, indent=2)


_TOOL_SPECS = [
    ("coze_sandbox_ffi_catalog", coze_sandbox_ffi_catalog,
     "Coze Windows 沙箱 FFI 目录 (参考 main.js koffi: TRAE_* 结构 + kernel32/advapi32 "
     "受限令牌 + Job-Object KILL_ON_JOB_CLOSE)。", {}),
    ("coze_sandbox_ffi_struct", coze_sandbox_ffi_struct,
     "查询 koffi 结构签名 (参考 TRAE_* 结构)。",
     {"name": "TRAE_SID_AND_ATTRIBUTES|TRAE_TRUSTEE_W|TRAE_EXPLICIT_ACCESS_W"}),
    ("coze_sandbox_ffi_restricted_token", coze_sandbox_ffi_restricted_token,
     "受限令牌参数面 (参考 SID/权限/Trustee 枚举)。", {}),
    ("coze_sandbox_ffi_job_object", coze_sandbox_ffi_job_object,
     "Job-Object 限制参数面 (参考 JOB_OBJECT_LIMIT_* 常量)。", {}),
]


class CozeSandboxFfiPlugin(Plugin):
    """参考 Coze Windows 受限令牌 + Job-Object 沙箱 FFI (koffi 结构/API 面)。"""

    name = "deep_integration.coze_sandbox_ffi"
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        for tool_name, handler, desc, props in _TOOL_SPECS:
            registry.register(Tool(
                name=tool_name,
                description=desc,
                parameters={
                    "type": "object",
                    "properties": {k: string_prop(v) for k, v in props.items()},
                    "required": [],
                },
                handler=handler, group="coze_sandbox_ffi",
            ))


__all__ = [
    "CozeSandboxFfiPlugin",
    "coze_sandbox_ffi_catalog", "coze_sandbox_ffi_struct",
    "coze_sandbox_ffi_restricted_token", "coze_sandbox_ffi_job_object",
]
