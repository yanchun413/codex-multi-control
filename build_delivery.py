"""打包已有便携 Python 与公开源码；不打包任何本机配置和运行数据。"""
import argparse
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def build(runtime):
    target = ROOT / 'delivery' / 'Codex-Multi-Control-Windows-x64.zip'
    target.parent.mkdir(exist_ok=True)
    names = ['server.py', 'agent.py', 'relay.py', 'security.py', 'core.py', 'setup_agent.py',
             'README.md', 'PRODUCT.md', 'DESIGN.md', '验证记录.md', '开始使用.cmd',
             '配置并启动.ps1', '启动新面板.ps1', '停止新面板.ps1']
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in ([ROOT / name for name in names] + list((ROOT / 'web').glob('*'))
                     + list((ROOT / 'deployment').glob('*'))):
            if path.is_file():
                archive.write(path, 'Codex-Multi-Control/' + path.relative_to(ROOT).as_posix())
        for path in Path(runtime).rglob('*'):
            rel = path.relative_to(runtime)
            if not path.is_file() or any(p in ('__pycache__', 'site-packages', 'test', 'tests', 'include', 'libs', 'Scripts', 'tcl', 'tkinter', 'idlelib', 'turtledemo', 'ensurepip') for p in rel.parts):
                continue
            archive.write(path, 'Codex-Multi-Control/runtime/' + rel.as_posix())
    with zipfile.ZipFile(target) as archive:
        assert archive.testzip() is None
        assert not any(Path(name).name.startswith('.') for name in archive.namelist())
    print(f'{target} ({target.stat().st_size / 1024 / 1024:.1f} MB)')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--runtime', required=True, type=Path)
    build(parser.parse_args().runtime)
