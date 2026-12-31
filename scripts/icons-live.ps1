# TUAN 四类活动图标 · PowerShell 动态预览
# 用法:  .\scripts\icons-live.ps1 [-Interval 0.09] [-Frames 40] [-Ascii] [-Kind search]
# 兼容 Windows PowerShell 5.1 (conhost) 与 PowerShell 7 / Windows Terminal。
param(
    [double]$Interval = 0.09,
    [int]$Frames = 0,
    [switch]$Ascii,
    [switch]$Caps,
    [string]$Kind = "all",
    [string]$Color = ""
)

$ErrorActionPreference = "Stop"

# 1) UTF-8: PowerShell 5.1 默认 OEM 代码页会把 Braille/中文写成问号。
#    [Console]::OutputEncoding 用于子进程输出解码, $OutputEncoding 用于管道。
try {
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
    $OutputEncoding = [Console]::OutputEncoding
    if ($PSVersionTable.PSVersion.Major -le 5) { chcp 65001 > $null }
} catch { Write-Warning "UTF-8 代码页设置失败, 将由 ASCII 降级兜底: $_" }

# 2) conhost 需显式开启 ANSI VT 解析; Python 侧 enable_windows_vt() 也会做,
#    这里先做一次, 保证启动横幅与错误信息同样按 ANSI 解析。
try {
    Add-Type -Namespace Tuan -Name Console -MemberDefinition @'
[DllImport("kernel32.dll")] public static extern IntPtr GetStdHandle(int n);
[DllImport("kernel32.dll")] public static extern bool GetConsoleMode(IntPtr h, out uint m);
[DllImport("kernel32.dll")] public static extern bool SetConsoleMode(IntPtr h, uint m);
[DllImport("kernel32.dll")] public static extern bool SetConsoleOutputCP(uint c);
'@ -ErrorAction SilentlyContinue
    $h = [Tuan.Console]::GetStdHandle(-11)
    $mode = [uint32]0
    if ([Tuan.Console]::GetConsoleMode($h, [ref]$mode)) {
        if (($mode -band 0x0004) -eq 0) {
            [void][Tuan.Console]::SetConsoleMode($h, ($mode -bor 0x0004))
        }
    }
    [void][Tuan.Console]::SetConsoleOutputCP(65001)
} catch { }

# 3) 定位仓库根 (脚本所在目录的上一级), 让 -m 的模块导入稳定。
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    $py = if (Get-Command python -ErrorAction SilentlyContinue) { "python" } else { "py -3" }
    $argsList = @("-m", "tuan_cli.tui.icons.live", "--interval", "$Interval", "--kind", $Kind)
    if ($Frames -gt 0) { $argsList += @("--frames", "$Frames") }
    if ($Ascii) { $argsList += "--ascii" }
    if ($Caps) { $argsList += "--caps" }
    if ($Color -ne "") { $argsList += @("--color", $Color) }
    if ($py -eq "py -3") {
        & py -3 @argsList
    } else {
        & python @argsList
    }
} finally {
    Pop-Location
}
