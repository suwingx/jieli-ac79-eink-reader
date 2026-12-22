# Read-only backup of the Ace-1S 16 MB SPI flash over USB (nothing is written).
# Puts the chip into Jieli ROM download mode, loads the read loader into RAM,
# reads the flash, then resets back to the stock firmware.
# Run from an elevated PowerShell if SCSI pass-through is denied.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$out  = Join-Path $root 'backup\ace1s_spiflash_16M.bin'
New-Item -ItemType Directory -Force -Path (Split-Path $out) | Out-Null
python (Join-Path $root 'jlwin\run_jl.py') --device jl:WL82 `
    "dump 0 0x100" `
    "read 0 0x1000000 $out" `
    "reset" 2>&1 | Tee-Object (Join-Path $root 'backup\backup_log.txt')