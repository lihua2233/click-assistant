$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
python -m pip install -r requirements.txt pyinstaller
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed' }
$version = python -c "from app_version import VERSION; print(VERSION)"
if ($LASTEXITCODE -ne 0) { throw 'Cannot read application version' }
python -c "from ui_theme import save_ico; save_ico('app.ico')"
if ($LASTEXITCODE -ne 0) { throw 'Cannot create application icon' }
python -m PyInstaller --noconfirm --onefile --windowed --icon app.ico --name "定时点击助手 v$version" --exclude-module tkinter --add-data 'digits.npz;.' --add-data 'calibration.npz;.' --add-data 'sandstorm.npz;.' --add-data 'recording_ocr.ps1;.' --add-data 'sponsor.jpg;.' click_assistant.py
if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
