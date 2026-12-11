$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $python)) {
        if (Get-Command python -ErrorAction SilentlyContinue) {
            & python -m venv .venv
        } elseif (Get-Command py -ErrorAction SilentlyContinue) {
            & py -3 -m venv .venv
        } else {
            throw 'Instala Python 3.11 o posterior y vuelve a ejecutar el script.'
        }
        if ($LASTEXITCODE -ne 0) { throw 'No se pudo crear el entorno de Python.' }
    }

    & $python -c 'import sys; sys.exit(sys.version_info < (3, 11))'
    if ($LASTEXITCODE -ne 0) { throw 'El entorno necesita Python 3.11 o posterior.' }

    $requirementsHash = (Get-FileHash -LiteralPath 'requirements.txt').Hash
    $stamp = Join-Path $PSScriptRoot '.venv/requirements.sha256'
    & $python -c 'import fastapi, uvicorn, multipart, dotenv, PIL, numpy, scipy' 2>$null
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $stamp) -or
        (Get-Content -Raw -LiteralPath $stamp).Trim() -ne $requirementsHash) {
        & $python -m pip install -r requirements.txt
        if ($LASTEXITCODE -ne 0) { throw 'No se pudieron instalar las dependencias de Python.' }
        Set-Content -LiteralPath $stamp -Value $requirementsHash
    }

    if (Get-Command npm.cmd -ErrorAction SilentlyContinue) {
        if (-not (Test-Path -LiteralPath 'jobs/node_modules/playwright/package.json')) {
            & npm.cmd ci --prefix jobs
            if ($LASTEXITCODE -ne 0) { Write-Warning 'Playwright sigue pendiente. Puedes preparar el guion, audio y proyectos.' }
        }
    } else {
        Write-Warning 'Instala Node.js para producir videos.'
    }

    $serverArgs = @('-m', 'uvicorn', 'backend.main:app', '--host', '127.0.0.1', '--port', '8000', '--workers', '1')
    if (Test-Path -LiteralPath '.env') { $serverArgs += @('--env-file', '.env') }
    Write-Host 'ExplicaMe: http://127.0.0.1:8000 (Ctrl+C para detener)'
    & $python @serverArgs
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
