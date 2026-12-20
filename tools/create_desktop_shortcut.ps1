# 使用统一启动器，保留其他同名桌面快捷方式。
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$launcher = Join-Path $projectRoot 'VisionSoul.cmd'
$desktopDirectory = [Environment]::GetFolderPath('DesktopDirectory')
if (-not (Test-Path -LiteralPath $launcher -PathType Leaf)) { throw '未找到 VisionSoul.cmd' }
$shortcutPath = Join-Path $desktopDirectory 'VisionSoul.lnk'
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
if (Test-Path -LiteralPath $shortcutPath) {
    $legacy = ($shortcut.WorkingDirectory -eq $projectRoot -and
        $shortcut.TargetPath -match '\\(msedge|chrome)\.exe$' -and
        $shortcut.Arguments -match '^--app=http://127\.0\.0\.1:(8000|8765)/app/$')
    if (-not $legacy -and ($shortcut.TargetPath -ne $launcher -or $shortcut.Arguments)) {
        throw '桌面已有其他同名入口，未覆盖。'
    }
}
$shortcut.TargetPath = $launcher
$shortcut.Arguments = ''
$shortcut.WorkingDirectory = $projectRoot
$shortcut.Description = 'VisionSoul 本机工作台，自动启动并打开 8765'
$shortcut.WindowStyle = 1
$shortcut.Save()
$verified = $shell.CreateShortcut($shortcutPath)
if ($verified.TargetPath -ne $launcher -or $verified.Arguments) { throw '快捷方式回读校验失败。' }
Write-Output "已核对 $shortcutPath -> $launcher"
