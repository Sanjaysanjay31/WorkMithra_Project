param([switch]$Demo, [switch]$CheckOnly, [switch]$SmokeTest)
$ErrorActionPreference = 'Stop'
$options = @()
if ($Demo) { $options += '--demo' }
if ($CheckOnly) { $options += '--check-only' }
if ($SmokeTest) { $options += '--smoke-test' }
python "$PSScriptRoot\start.py" @options
exit $LASTEXITCODE
