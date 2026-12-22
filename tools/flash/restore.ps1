# Restore the stock firmware from the 16MB backup over USB (the "undo" button).
# Puts the chip in ROM download mode and writes the backup back to SPI flash.
# Run from an elevated PowerShell. Device must be powered on (UDISK) or in download mode.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$bak  = Join-Path $root 'backup\ace1s_spiflash_16M.bin'
if (-not (Test-Path $bak)) { throw "backup not found: $bak" }
# write the whole 16MB backup back (erase+write handled by the tool per sector)
python (Join-Path $root 'jlwin\run_jl.py') --device jl:WL82 `
    "write 0 $bak" `
    "reset" 2>&1 | Tee-Object (Join-Path $root 'backup\restore_log.txt')