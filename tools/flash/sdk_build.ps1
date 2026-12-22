# Reusable JieLi SDK build helper for Windows.
# usage: powershell -ExecutionPolicy Bypass -File jlwin/sdk_build.ps1 -BoardDir <app/board/wl82 path>
param(
    [Parameter(Mandatory=$true)][string]$BoardDir,
    [string]$Targets = ''
)
$ErrorActionPreference = 'Continue'
$env:TMP='D:\NewProject\jieli-ac79\tmp'; $env:TEMP='D:\NewProject\jieli-ac79\tmp'; $env:TMPDIR='D:/NewProject/jieli-ac79/tmp'
New-Item -ItemType Directory -Force 'D:\NewProject\jieli-ac79\tmp' | Out-Null
$env:PATH = 'D:\NewProject\jieli-ac79\jl-tc\pi32\bin;C:\Program Files\Git\usr\bin;C:\Program Files\Git\bin;' + $env:PATH
$env:SHELL = 'C:/Program Files/Git/usr/bin/sh.exe'
$env:OS = 'Windows_NT'
Set-Location $BoardDir
$mkargs = @('TOOL_DIR=D:/NewProject/jieli-ac79/jl-tc/pi32/bin','MKDIR=mkdir -p','RM=rm -rf','LINK_AT=0','-j4')
if ($Targets) { $mkargs += $Targets.Split(' ') }
& 'D:\NewProject\jieli-ac79\jl-tc\pi32\bin\make.exe' @mkargs 2>&1 | Tee-Object 'D:\NewProject\sdk_build.log'
Write-Output ('make exit: ' + $LASTEXITCODE)