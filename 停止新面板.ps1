$ErrorActionPreference='Stop'
$pidFile=Join-Path $PSScriptRoot '.pid'
if(!(Test-Path -LiteralPath $pidFile)){Write-Host '没有本项目进程记录';return}
$processId=[int](Get-Content -LiteralPath $pidFile)
$processInfo=Get-CimInstance Win32_Process -Filter "ProcessId=$processId"
$expected=Join-Path $PSScriptRoot 'desktop.py'
if($processInfo -and $processInfo.CommandLine.Contains($expected)){Stop-Process -Id $processId;Remove-Item -LiteralPath $pidFile;Write-Host '已停止新面板。'}elseif($processInfo){throw 'PID 已被其他程序使用，未停止。'}else{Remove-Item -LiteralPath $pidFile;Write-Host '进程已经退出。'}
