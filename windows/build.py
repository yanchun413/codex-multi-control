"""From repository root: python windows/build.py NEW_BUILD_DIR ELECTRON_RUNTIME"""
import sys, shutil, json, subprocess, zipfile, hashlib
from pathlib import Path
from brand import embed_icon
work=Path(sys.argv[1]).resolve()
client=work/'CodexSuiXing'
bridge=work/'CodexBridge'
out=work/'releases'
out.mkdir(parents=True)
shutil.copytree(sys.argv[2],client)
(client/'electron.exe').rename(client/'CodexSuiXing.exe')
(client/'resources/default_app.asar').unlink(missing_ok=True)
embed_icon(client/'CodexSuiXing.exe','windows/client.ico')
app=client/'resources/app'
(app/'ui').mkdir(parents=True)
for f in ['index.html','app.js','replies.js','markdown-it.min.js','style.css','mark.svg']:
    shutil.copyfile(Path('web')/f,app/'ui'/f)
for f in ('package.json','main.cjs','tray.cjs','preload.cjs','icon.png','client.ico'):shutil.copyfile(Path('windows')/f,app/f)
shutil.copytree(Path(sys.base_prefix),bridge/'runtime',ignore=shutil.ignore_patterns('site-packages','Scripts','__pycache__','*.pyc','*.pyo'))
for f in ('bridge.py','agent.py','core.py','relay.py','sync.py'):
    shutil.copyfile(f,bridge/f)
(bridge/'启动桥接器.cmd').write_bytes(b'@echo off\r\ncd /d "%~dp0"\r\nstart "" "runtime\\pythonw.exe" -B "bridge.py"\r\n')
(bridge/'停止桥接器.cmd').write_bytes(b'@echo off\r\nif exist "%~dp0data\\bridge.pid" type nul > "%~dp0data\\stop"\r\n')
for p in (client,bridge):
    assert not any(f.name in ('.private','.config.json','identity.json','.requests.sqlite','data','logs','updates','cache','android.p12') and len(f.relative_to(p).parts)<3 for f in p.rglob('*'))
    subprocess.run(['ISCC.exe','/Q',f'/DProduct={p.name}',f'/DStage={p}',f'/O{out}','windows/installer.iss'],check=True)
    print('installer ready',p.name)
    with zipfile.ZipFile(out/(p.name+('-3.0.5.zip' if p==client else '-3.0.0.zip')),'w',zipfile.ZIP_DEFLATED,compresslevel=2) as z:
        for f in sorted(p.rglob('*')):
            if f.is_file():z.write(f,f.relative_to(work))
    print('portable ready',p.name)
shutil.copyfile('dist/CodexDesk.apk',out/'CodexDesk-3.0.0.apk')
def item(f):
    with f.open('rb') as file:
        return {'file':f.name,'bytes':f.stat().st_size,'version':f.stem.split('-')[-1],'sha256':hashlib.file_digest(file,'sha256').hexdigest()}
for f in sorted(out.iterdir()):print(item(f))
(out/'windows.json').write_text(json.dumps(item(out/'CodexSuiXing-3.0.5.exe')),encoding='utf8')
