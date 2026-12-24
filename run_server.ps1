$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Missing Python environment. Run setup.cmd first.'
}
& $python -E -s -B -X utf8 -u (Join-Path $PSScriptRoot 'src\server.py')
exit $LASTEXITCODE
