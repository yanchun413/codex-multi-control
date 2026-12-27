param([Parameter(Mandatory=$true)][string]$BuildRoot,[string]$SigningDir='')
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$tools = Join-Path $env:ANDROID_HOME 'build-tools\36.0.0'
$platform = Join-Path $env:ANDROID_HOME 'platforms\android-35\android.jar'
$java = Join-Path $env:JAVA_HOME 'bin'
$build = Join-Path $BuildRoot ('apk-' + [guid]::NewGuid().ToString('N'))
$private = if ($SigningDir) { (Resolve-Path -LiteralPath $SigningDir).Path } else { Join-Path (Get-Location) '.private' }
$apk = Join-Path (Get-Location) 'dist\CodexDesk.apk'
New-Item -ItemType Directory -Force -Path "$build\classes","$build\dex","dist",$private | Out-Null
function Invoke-AndroidTool {
    $file = $args[0]
    $params = $args[1..($args.Length-1)]
    & $file @params
    if ($LASTEXITCODE) { throw "Failed to run $file" }
}
Invoke-AndroidTool "$tools\aapt2.exe" compile --dir android/res -o "$build\res.zip"
New-Item -ItemType Directory -Force -Path "$build\assets" | Out-Null
foreach($file in 'index.html','app.js','style.css','mark.svg','replies.js','markdown-it.min.js'){Copy-Item -LiteralPath "web/$file" -Destination "$build/assets/$file"}
Invoke-AndroidTool "$tools\aapt2.exe" link -A "$build\assets" -I $platform --manifest android/AndroidManifest.xml -o "$build\base.apk" "$build\res.zip"
Invoke-AndroidTool "$java\javac.exe" -encoding UTF-8 --release 8 -classpath $platform -d "$build\classes" android/MainActivity.java android/AppUpdate.java
Invoke-AndroidTool "$java\jar.exe" cf "$build\app.jar" -C "$build\classes" .
Invoke-AndroidTool "$tools\d8.bat" --release --min-api 26 --lib $platform --output "$build\dex" "$build\app.jar"
Invoke-AndroidTool "$java\jar.exe" uf "$build\base.apk" -C "$build\dex" classes.dex
Invoke-AndroidTool "$tools\zipalign.exe" -f 4 "$build\base.apk" "$build\aligned.apk"
$ks = "$private\android.p12"
$passfile = "$private\android.pass"
if ($SigningDir -and (!(Test-Path $ks) -or !(Test-Path $passfile))) {throw 'Missing release signing key'}
if (!(Test-Path $ks)) {
    $buffer = New-Object byte[] 32
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($buffer)
    [IO.File]::WriteAllText($passfile,[Convert]::ToBase64String($buffer))
    Invoke-AndroidTool "$java\keytool.exe" -genkeypair -alias codexdesk -keystore $ks -storetype PKCS12 -keyalg RSA -keysize 3072 -validity 10000 -dname 'CN=CodexDesk' '-storepass:file' $passfile
}
Invoke-AndroidTool "$tools\apksigner.bat" sign --ks $ks --ks-pass "file:$passfile" --out $apk "$build\aligned.apk"
Invoke-AndroidTool "$tools\apksigner.bat" verify --verbose $apk
Get-FileHash $apk
