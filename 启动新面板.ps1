param([string]$PythonPath)
$ErrorActionPreference='Stop'
$projectDir=$PSScriptRoot
if(!(Test-Path -LiteralPath (Join-Path $projectDir '.config.json'))){throw '请先运行 配置并启动.ps1'}
$pythonExe=if($PythonPath){$PythonPath}else{Join-Path $projectDir '.venv\Scripts\python.exe'}
if(!(Test-Path -LiteralPath $pythonExe)){throw '请先安装 requirements.txt 中的依赖'}
$config=Get-Content -LiteralPath (Join-Path $projectDir '.config.json') -Raw | ConvertFrom-Json
$existing=Get-NetTCPConnection -State Listen -LocalPort $config.port -ErrorAction SilentlyContinue
if($existing){throw "端口 $($config.port) 已占用，请先确认是否本项目已运行。"}
$proc=Start-Process -FilePath $pythonExe -ArgumentList @('-B','-X','utf8',('"'+(Join-Path $projectDir 'desktop.py')+'"')) -WorkingDirectory $projectDir -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $projectDir '.stdout.log') -RedirectStandardError (Join-Path $projectDir '.stderr.log')
$proc.Id | Set-Content -LiteralPath (Join-Path $projectDir '.pid')
Start-Sleep -Seconds 2
if($proc.HasExited){throw '启动失败，请查看 .stderr.log'}
Write-Host "本机入口 http://127.0.0.1:$($config.port)"
Write-Host "云端入口 $($config.hubUrl)manage/"
