param([switch]$Benchmark)
$ErrorActionPreference = 'Stop'
$options = @()
if ($Benchmark) { $options += '--benchmark' }
python "$PSScriptRoot\test.py" @options
exit $LASTEXITCODE
