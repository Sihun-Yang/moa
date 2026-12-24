# 모아 설치: Python 찾기 → 이 폴더 안에 전용 환경(.venv) 만들기 → 부품 깔기 → 바탕화면 아이콘 → 모아 켜기
# 다시 실행해도 됩니다(이미 된 단계는 금방 지나갑니다). data 폴더는 건드리지 않습니다.
param([switch]$NoShortcut, [switch]$NoStart)

$ErrorActionPreference = "Continue"
$App = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $App
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

function Step($n, $t) { Write-Host ""; Write-Host "[$n/5] $t" -ForegroundColor Cyan }
function Fail($t) { Write-Host ""; Write-Host "설치를 멈췄습니다: $t" -ForegroundColor Red; exit 1 }

function Find-Python {
    $cands = @()
    $cands += , @("py", "-3.12")
    $cands += , @("py", "-3.13")
    foreach ($d in "Python312", "Python313") {
        foreach ($root in "$env:LOCALAPPDATA\Programs\Python", "$env:ProgramFiles") {
            if (Test-Path "$root\$d\python.exe") { $cands += , @("$root\$d\python.exe") }
        }
    }
    $cands += , @("python")
    foreach ($c in $cands) {
        try {
            $rest = @(); if ($c.Count -gt 1) { $rest = $c[1..($c.Count - 1)] }
            $out = & $c[0] @rest -c "import sys;print('%d.%d|%s' % (sys.version_info[0], sys.version_info[1], sys.executable))" 2>$null
            if ($LASTEXITCODE -eq 0 -and "$out" -match '^3\.(12|13)\|(.+)$') { return $Matches[2].Trim() }
        } catch {}
    }
    return $null
}

Write-Host "모아 설치를 시작합니다." -ForegroundColor Green
Write-Host "설치 위치: $App"

# ── 1. Python ──
Step 1 "Python 확인"
$py = Find-Python
if (-not $py) {
    Write-Host "Python 3.12가 없습니다."
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Fail "https://www.python.org/downloads/ 에서 Python 3.12를 설치한 뒤 설치.bat 을 다시 실행해 주세요. (설치 화면에서 'Add python.exe to PATH'를 체크)"
    }
    $a = Read-Host "지금 Python 3.12를 설치할까요? (Y/N)"
    if ($a -notmatch '^[Yy]') { Fail "Python 3.12를 설치한 뒤 다시 실행해 주세요." }
    winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
    $py = Find-Python
    if (-not $py) { Fail "Python 설치를 확인하지 못했습니다. 이 창을 닫고 설치.bat 을 다시 실행해 주세요." }
}
Write-Host "Python: $py"

# ── 2. 전용 환경 ──
Step 2 "모아 전용 환경 만들기 (.venv)"
$vpy = Join-Path $App ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $vpy)) {
    & $py -m venv (Join-Path $App ".venv")
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $vpy)) { Fail "전용 환경을 만들지 못했습니다." }
}
Write-Host "준비됨"

# ── 3. 부품 ──
Step 3 "부품 깔기 (처음엔 5~10분, 300MB쯤 내려받습니다)"
& $vpy -m pip install --disable-pip-version-check -r (Join-Path $App "requirements.txt")
if ($LASTEXITCODE -ne 0) { Fail "부품을 깔지 못했습니다. 인터넷 연결을 확인하고 다시 실행해 주세요. 회사 보안 프로그램이 막는 경우도 있습니다." }
& $vpy -c "import webview, win32com.client, pythoncom, fitz, docx, openpyxl, pptx, reportlab, PIL, numpy, holidays, olefile, soundcard, faster_whisper"
if ($LASTEXITCODE -ne 0) { Fail "부품은 깔렸지만 불러오지 못했습니다. 위 오류 글을 만든 사람에게 보내 주세요." }
Write-Host "부품 준비됨"

# ── 4. 필요한 프로그램 확인 ──
Step 4 "아웃룩·Claude 확인"
$warn = 0
if (Test-Path "Registry::HKEY_CLASSES_ROOT\Outlook.Application\CLSID") { Write-Host "아웃룩: 있음" }
else { $warn++; Write-Host "아웃룩: 설치형 아웃룩(클래식)을 찾지 못했습니다. 웹 아웃룩이나 '새 Outlook' 앱만으로는 모아를 쓸 수 없습니다." -ForegroundColor Yellow }

$claude = @("$env:USERPROFILE\.local\bin\claude.exe", "$env:LOCALAPPDATA\Microsoft\WinGet\Links\claude.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $claude) { $g = Get-Command claude.exe -ErrorAction SilentlyContinue; if ($g) { $claude = $g.Source } }
if ($claude) { Write-Host "Claude Code: 있음" }
else {
    $warn++
    Write-Host "Claude Code: 찾지 못했습니다. AI 기능을 쓰려면 아래 두 가지가 필요합니다." -ForegroundColor Yellow
    Write-Host "  1) https://claude.com/claude-code 의 안내대로 Claude Code 설치 (유료 구독 필요)"
    Write-Host "  2) 터미널에서 claude 를 한 번 실행해 내 계정으로 로그인"
}

$wv = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
$hasWv = @("HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\$wv", "HKLM:\SOFTWARE\Microsoft\EdgeUpdate\Clients\$wv", "HKCU:\SOFTWARE\Microsoft\EdgeUpdate\Clients\$wv") | Where-Object { Test-Path $_ }
if (-not $hasWv) { $warn++; Write-Host "화면 부품(WebView2)을 찾지 못했습니다. 모아 창이 안 뜨면 'Microsoft Edge WebView2 런타임'을 설치해 주세요." -ForegroundColor Yellow }

# ── 5. 아이콘·켜기 ──
Step 5 "바탕화면 아이콘 만들고 켜기"
if ($NoShortcut) { Write-Host "아이콘 만들기는 건너뜁니다." }
else {
    & $vpy (Join-Path $App "app.py") install
    if ($LASTEXITCODE -ne 0) { $warn++; Write-Host "아이콘을 만들지 못했습니다. .venv\Scripts\pythonw.exe 로 app.py 를 직접 실행해도 됩니다." -ForegroundColor Yellow }
}
if (-not $NoStart) {
    Start-Process -FilePath (Join-Path $App ".venv\Scripts\pythonw.exe") -ArgumentList ('"' + (Join-Path $App "app.py") + '"') -WorkingDirectory $App
    Write-Host "모아를 켰습니다. 화면 왼쪽에 모아가 뜨고, 처음 설정 화면이 열립니다."
}

Write-Host ""
if ($warn) { Write-Host "설치는 끝났지만 위의 노란 글 $warn 건을 확인해 주세요." -ForegroundColor Yellow }
else { Write-Host "설치가 끝났습니다." -ForegroundColor Green }
exit 0
