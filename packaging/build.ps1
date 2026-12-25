# Run in a clean checkout with a dedicated Python 3.13 x64 virtual environment.
# Place the official Python embeddable distribution in build\runtime
# and the Inno Setup compiler in build\inno.
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$python = (Resolve-Path .venv\Scripts\python.exe).Path
$compiler = (Resolve-Path build\inno\ISCC.exe).Path
function Invoke-VyronixPython {
    & $python @args
    if ($LASTEXITCODE -ne 0) { throw "Python build step failed." }
}
if (!(Test-Path build\runtime\python313.zip)) {throw "Missing embedded Python 3.13."}
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path (Get-Location) 'build\browsers'
Invoke-VyronixPython -m pip install -r packaging\requirements-win313.txt
Invoke-VyronixPython -m pip install --no-deps -e .
Invoke-VyronixPython -m pip check
Invoke-VyronixPython -m vyronix.voice.models
Invoke-VyronixPython -c "from pathlib import Path; from vyronix.voice.models import HASHES; p=Path('data/models'); assert set(HASHES)=={f.relative_to(p).as_posix() for f in p.rglob('*') if f.is_file()}"
Invoke-VyronixPython -m playwright install --only-shell chromium
Invoke-VyronixPython -m pytest -ra
Invoke-VyronixPython -m PyInstaller --noconfirm --clean --name VYRONIX --onefile --windowed --specpath build --distpath build\launcher --workpath build\boot packaging\launch.py
Invoke-VyronixPython packaging\bundle.py
& $compiler /Q packaging\Vyronix.iss
if ($LASTEXITCODE -ne 0) {throw "Installer compilation failed."}
Get-FileHash dist\VYRONIX-Setup.exe -Algorithm SHA256
