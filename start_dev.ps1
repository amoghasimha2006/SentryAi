# SentryAI Local Development Launcher (Windows PowerShell)
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Write-Host "Starting SentryAI Backend (http://127.0.0.1:8000) and Frontend (http://localhost:5173)..." -ForegroundColor Cyan

Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$Root\backend'; `$env:PYTHONPATH='$Root\backend'; python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$Root\frontend'; npm run dev"
