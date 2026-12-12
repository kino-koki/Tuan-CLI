# install-pwsh7.ps1 —— 在【能联网】的环境下运行,一键装好 PowerShell 7 并设为常用。
#
# 为什么需要这个脚本:
#   当前这台机器处于受控网络 —— hosts 文件把 27 个 github 域名指向 127.0.0.1,
#   download.microsoft.com 上游 DNS 解析失败。所以 winget / 直链都下不动 pwsh 7。
#   切到能访问 microsoft.com / github.com 的网络(手机热点 / 家庭宽带 / 关掉代理白名单)后,
#   在 PowerShell 里运行本脚本即可。
#
# 用法(在【现有】PowerShell 里):
#   powershell -ExecutionPolicy Bypass -File "G:\Tuan-CLI\install-pwsh7.ps1"
#
# 脚本做的事:
#   1) 优先 winget 用户态安装(免管理员);
#   2) winget 不可用则回退到官方 MSI 直链(需管理员);
#   3) 校验 pwsh 7 可用并打印启动耗时(应 ~100-200ms, 即 ms 级);
#   4) 把 pwsh 7 目录加入【用户】PATH(免管理员, 新开的终端生效)。

$ErrorActionPreference = 'Stop'

Write-Host '== 1/4 预检:当前网络能否访问微软下载源 ==' -ForegroundColor Cyan
$dlOk = $false
try {
    $ip = [System.Net.Dns]::GetHostAddresses('download.microsoft.com')
    $dlOk = $true
    Write-Host "  download.microsoft.com 解析成功: $($ip[0])"
} catch {
    Write-Host '  [!] download.microsoft.com 仍不可解析 —— 当前网络依旧受限,' -ForegroundColor Yellow
    Write-Host '      请切换到能访问微软的网络(手机热点/家庭宽带)后再运行本脚本。' -ForegroundColor Yellow
}

if ($dlOk) {
    Write-Host '== 2/4 安装 PowerShell 7 ==' -ForegroundColor Cyan
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    $installed = $false
    if ($winget) {
        try {
            Write-Host '  尝试 winget(用户态, 免管理员)...'
            & $winget install --id Microsoft.PowerShell --scope user --silent `
                --accept-package-agreements --accept-source-agreements
            $installed = $LASTEXITCODE -eq 0
        } catch { Write-Host "  winget 失败: $_" -ForegroundColor Yellow }
    }
    if (-not $installed) {
        Write-Host '  回退到官方 MSI 直链(将弹出 UAC 需管理员)...' -ForegroundColor Yellow
        $msi = Join-Path $env:TEMP 'PowerShell-7-win-x64.msi'
        # 官方稳定版 MSI 直链( aka.ms 短链会 302 到 download.microsoft.com )
        Invoke-WebRequest -Uri 'https://aka.ms/install-powershell.ps1' -OutFile (Join-Path $env:TEMP 'ips.ps1') -UseBasicParsing
        & (Join-Path $env:TEMP 'ips.ps1') -UseMSI -Quiet
        $installed = $true
    }

    Write-Host '== 3/4 校验 pwsh 7 + 测启动耗时 ==' -ForegroundColor Cyan
    $pwshExe = @(
        "$env:ProgramFiles\PowerShell\7\pwsh.exe",
        "$env:LOCALAPPDATA\Microsoft\PowerShell\7\pwsh.exe",
        "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\Microsoft.PowerShell*\pwsh.exe"
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $pwshExe) { throw '未找到 pwsh.exe —— 安装可能没成功。' }
    Write-Host "  找到: $pwshExe"
    # 在【本】进程里直接测 pwsh 7 的启动耗时 (避免嵌套引号 / 再 spawn 一层)
    $t = 1..10 | ForEach-Object {
        (Measure-Command { & $pwshExe -NoProfile -Command 'exit' }).TotalMilliseconds
    }
    $min = [math]::Round(($t | Measure-Object -Minimum).Minimum)
    $p50 = [math]::Round(($t | Sort-Object)[5])
    Write-Host ("  pwsh 7 启动: min={0}ms  p50={1}ms   (对比 PS5.1 的 ~1900ms)" -f $min, $p50) -ForegroundColor Green

    Write-Host '== 4/4 把 pwsh 7 加入用户 PATH(免管理员)==' -ForegroundColor Cyan
    $dir = Split-Path $pwshExe
    $k = 'HKCU:\Environment'
    $cur = (Get-ItemProperty $k -Name Path).Path
    if ($cur -notlike "*$dir*") {
        Set-ItemProperty $k -Name Path -Value ("$dir;" + $cur) -Type ExpandString
        Write-Host "  已把 $dir 加入用户 PATH(新开的终端生效)"
    } else {
        Write-Host '  用户 PATH 里已有, 跳过'
    }

    Write-Host ''
    Write-Host '[完成] 现在: 新开一个终端输入 pwsh 即可用 ms 级的 PowerShell 7。' -ForegroundColor Green
    Write-Host '       想让 Windows Terminal 默认用它: 设置 → 默认配置文件 → PowerShell (pwsh)。'
} else {
    Write-Host ''
    Write-Host '[中止] 网络仍受限, 未做任何改动。换网后再跑本脚本即可。' -ForegroundColor Red
}
