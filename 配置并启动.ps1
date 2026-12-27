$ErrorActionPreference='Stop'
if (!(Test-Path -LiteralPath (Join-Path $PSScriptRoot '.config.json'))){throw '仅限已绑定的公司电脑，禁止其他电脑注册。'}
& (Join-Path $PSScriptRoot '启动新面板.ps1')
