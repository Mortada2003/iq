# One-command setup of the trading firm on a Windows computer or Windows VPS.
#
# Open PowerShell on the Windows machine and paste:
#   irm https://raw.githubusercontent.com/Mortada2003/iq/ccr-f96d9c25-oo9ndt/trading_firm/setup_windows.ps1 | iex
#
# It installs (only what is missing): Python 3.12, MetaTrader 5, the firm's code and its Python packages,
# then puts a "Trading Firm" shortcut on the desktop and starts the dashboard with Windows.
# Running it again updates the code and keeps what the firm learned (brain\), your accounts and config.json.

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # much faster downloads
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Branch   = 'ccr-f96d9c25-oo9ndt'
$CodeZip  = "https://codeload.github.com/Mortada2003/iq/zip/refs/heads/$Branch"
$PyUrl    = 'https://www.python.org/ftp/python/3.12.8/python-3.12.8-amd64.exe'
$Mt5Url   = 'https://download.mql5.com/cdn/web/metaquotes.software.corp/mt5/mt5setup.exe'
$Dest     = Join-Path $env:USERPROFILE 'trading_firm'
$Work     = Join-Path $env:TEMP 'trading-firm-setup'

function Say($msg)  { Write-Host "==> $msg" -ForegroundColor Cyan }
function Ok($msg)   { Write-Host "    OK: $msg" -ForegroundColor Green }
function Fail($msg) { Write-Host "    ERROR: $msg" -ForegroundColor Red; throw $msg }

function Get-File($url, $path) {
    for ($i = 1; $i -le 3; $i++) {
        try { Invoke-WebRequest -Uri $url -OutFile $path -UseBasicParsing; return }
        catch { if ($i -eq 3) { Fail "download failed: $url ($($_.Exception.Message))" }; Start-Sleep -Seconds (3 * $i) }
    }
}

# Only run installers that are really signed by their makers.
function Assert-Signed($path, $publisher) {
    $sig = Get-AuthenticodeSignature -FilePath $path
    if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch [regex]::Escape($publisher)) {
        Fail "$path is not signed by $publisher - not running it"
    }
    Ok "signed by $publisher"
}

function Test-Python($exe) {
    try {
        $v = & $exe -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        if (-not $v) { return $false }
        $major, $minor = "$v".Trim().Split('.') | ForEach-Object { [int]$_ }
        return ($major -eq 3 -and $minor -ge 10 -and $minor -le 13)
    } catch { return $false }
}

New-Item -ItemType Directory -Force -Path $Work | Out-Null

# ------------------------------------------------------------------ 1. Python
Say 'Python'
$Py = $null
$candidates = @(
    (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'),
    (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python311\python.exe'),
    (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\python.exe'),
    (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python310\python.exe')
)
foreach ($c in $candidates) { if ((Test-Path $c) -and (Test-Python $c)) { $Py = $c; break } }
if (-not $Py) {
    $exe = Join-Path $Work 'python-setup.exe'
    Get-File $PyUrl $exe
    Assert-Signed $exe 'Python Software Foundation'
    (Start-Process -FilePath $exe -PassThru -ArgumentList '/quiet', 'InstallAllUsers=0', 'PrependPath=1', 'Include_launcher=1', 'Include_test=0').WaitForExit()
    $Py = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
    if (-not (Test-Python $Py)) { Fail 'Python did not install' }
}
Ok $Py

# ------------------------------------------------------------------ 2. MetaTrader 5
Say 'MetaTrader 5'
$Terminal = $null
$known = @(
    (Join-Path $env:ProgramFiles 'MetaTrader 5\terminal64.exe'),
    (Join-Path $env:ProgramFiles 'JustMarkets MetaTrader 5\terminal64.exe')
)
foreach ($k in $known) { if (Test-Path $k) { $Terminal = $k; break } }
if (-not $Terminal) {
    $found = Get-ChildItem -Path $env:ProgramFiles -Filter terminal64.exe -Recurse -Depth 2 -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($found) { $Terminal = $found.FullName }
}
if (-not $Terminal) {
    $exe = Join-Path $Work 'mt5setup.exe'
    Get-File $Mt5Url $exe
    Assert-Signed $exe 'MetaQuotes'
    Write-Host '    installing (it downloads the rest itself, a few minutes)...'
    # wait for the installer itself only: it opens MT5 when it finishes, and that must not block us
    (Start-Process -FilePath $exe -ArgumentList '/auto' -PassThru).WaitForExit()
    for ($i = 0; $i -lt 60 -and -not (Test-Path $known[0]); $i++) { Start-Sleep -Seconds 5 }
    if (-not (Test-Path $known[0])) { Fail 'MetaTrader 5 did not install. Install it by hand from justmarkets.com, then run this again.' }
    $Terminal = $known[0]
    # the installer opens MT5 when it is done; leave it open for the first login
}
Ok $Terminal

# ------------------------------------------------------------------ 3. The firm's code
Say 'Trading firm code'
$zip = Join-Path $Work 'code.zip'
Get-File $CodeZip $zip
$unz = Join-Path $Work 'code'
if (Test-Path $unz) { Remove-Item -Recurse -Force $unz }
Expand-Archive -Path $zip -DestinationPath $unz
$src = Get-ChildItem -Path $unz -Directory | Select-Object -First 1
$src = Join-Path $src.FullName 'trading_firm'
if (-not (Test-Path (Join-Path $src 'server.py'))) { Fail 'the downloaded code has no trading_firm\server.py' }
New-Item -ItemType Directory -Force -Path $Dest | Out-Null
# copy everything, but never overwrite what is yours: the brain, saved accounts and your settings
$keep = @('config.json', 'accounts.json')
Get-ChildItem -Path $src -Force | ForEach-Object {
    if ($_.PSIsContainer) {
        if ($_.Name -in @('tests', '__pycache__')) { return }
        Copy-Item -Path $_.FullName -Destination $Dest -Recurse -Force
    } elseif ($keep -notcontains $_.Name -or -not (Test-Path (Join-Path $Dest $_.Name))) {
        Copy-Item -Path $_.FullName -Destination $Dest -Force
    }
}
Ok $Dest

# ------------------------------------------------------------------ 4. Python packages
Say 'Python packages (pandas, numpy, MetaTrader5)'
& $Py -m pip install --disable-pip-version-check -q --upgrade pip
& $Py -m pip install --disable-pip-version-check -q -r (Join-Path $Dest 'requirements.txt')
if ($LASTEXITCODE -ne 0) { Fail 'pip could not install the packages' }
& $Py -c "import MetaTrader5, pandas, numpy; print('    MetaTrader5', MetaTrader5.__version__)"
if ($LASTEXITCODE -ne 0) { Fail 'the packages do not import' }

# ------------------------------------------------------------------ 5. Shortcuts + keep running
Say 'Shortcuts'
$shell = New-Object -ComObject WScript.Shell
$targets = @(
    (Join-Path ([Environment]::GetFolderPath('Desktop')) 'Trading Firm.lnk'),
    (Join-Path ([Environment]::GetFolderPath('Startup')) 'Trading Firm.lnk')
)
foreach ($t in $targets) {
    $lnk = $shell.CreateShortcut($t)
    $lnk.TargetPath = Join-Path $Dest 'START.bat'
    $lnk.WorkingDirectory = $Dest
    $lnk.Save()
}
Ok 'desktop shortcut + starts with Windows'
try { powercfg /change standby-timeout-ac 0 | Out-Null; powercfg /change hibernate-timeout-ac 0 | Out-Null; Ok 'sleep turned off' } catch { }

Say 'Starting the dashboard'
Start-Process -FilePath (Join-Path $Dest 'START.bat') -WorkingDirectory $Dest

Write-Host ''
Write-Host 'DONE. Two things only you can do, once:' -ForegroundColor Yellow
Write-Host '  1) In MetaTrader 5: File > Login to Trade Account. Type JustMarkets in the server box,'
Write-Host '     pick your server, enter your login and password, and tick "Save password".'
Write-Host '  2) Press the "Algo Trading" button in MT5 until it turns green.'
Write-Host 'Then in the dashboard (http://127.0.0.1:8765): Accounts tab > add your account > Test > Start.'
Write-Host "MT5 path for the account form: $Terminal"
