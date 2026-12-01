$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$projectPython = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $projectPython)) {
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Não foi possível criar o ambiente Python.' }
    & $projectPython -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw 'Não foi possível instalar as dependências.' }
}
& $projectPython manage.py migrate
if ($LASTEXITCODE -ne 0) { throw 'Falha ao preparar o banco de dados.' }
Write-Host 'Acesse http://127.0.0.1:8000 . Para criar o primeiro gestor, use manage.py createsuperuser conforme o README.'
& $projectPython manage.py runserver 127.0.0.1:8000
