# Rebuilds the mutual fund analysis dataset end to end.
# First run is slow (Internet Archive history ~2 h, AMFI/Groww validation downloads ~15 min); later runs use caches.
# Usage:  powershell -ExecutionPolicy Bypass -File .\run_all.ps1   [-SkipHistory]
param([switch]$SkipHistory)
$ErrorActionPreference = "Stop"
Set-Location "$PSScriptRoot\scripts"
py s01_universe.py          # fund list from AMFI (plan/option labels resolved via Groww)
py s02_nav.py               # daily NAV history (mfapi.in mirror of AMFI)
py s04_compute.py           # returns, risk, alpha, ranks
py s03_groww.py             # current managers, holdings, AUM, expense ratio
if (-not $SkipHistory) { py -u s05_wayback.py }   # archived Groww pages -> manager & portfolio history
py s06_mgr_sector.py        # manager-change and sector/asset-mix-change measures
py -u s08_validate.py       # triangulate NAVs vs AMFI official + Groww; writes AMFI corrections
py s04_compute.py           # recompute with AMFI corrections applied
py s06_mgr_sector.py
& "$PSScriptRoot\.venv\Scripts\python.exe" s07_excel.py
py -u s09_app_export.py      # web-app data files -> output\app (see PUBLISH.md)
Set-Location $PSScriptRoot
