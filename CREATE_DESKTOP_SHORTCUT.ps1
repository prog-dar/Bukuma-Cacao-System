$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$target = Join-Path $root 'BUKUMA_HOME.bat'
if (-not (Test-Path -LiteralPath $target -PathType Leaf)) {throw 'BUKUMA_HOME.bat missing.'}
$desktop = [Environment]::GetFolderPath('Desktop')
if (-not $desktop) {throw 'Desktop path could not be identified.'}
$shortcutPath = Join-Path $desktop 'Bukuma Cacao - Easy Start.lnk'
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut($shortcutPath)
$link.TargetPath = $target
$link.WorkingDirectory = $root
$link.Description = 'Open Bukuma Cacao Easy Start dashboard'
$link.IconLocation = "$env:SystemRoot\System32\shell32.dll,21"
$link.Save()
Write-Host "Desktop shortcut created: $shortcutPath"
