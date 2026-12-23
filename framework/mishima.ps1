$py = Join-Path $HOME 'AppData\Local\Programs\Python\Python312\python.exe'
if (!(Test-Path $py)) { $py = 'python' }
& $py -B "$PSScriptRoot\mishima.py" @args
exit $LASTEXITCODE
