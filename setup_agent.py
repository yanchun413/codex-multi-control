"""在另一台 Windows 电脑运行；不安装软件，不携带任何账号口令。"""
import argparse
import base64
import getpass
import json
import socket
import urllib.request
import uuid
from pathlib import Path

from relay import atomic_json
from security import password_record

ROOT = Path(__file__).resolve().parent


def configure(hub, name, username, password, path=ROOT / '.config.json'):
    if not hub.startswith('https://'):
        raise ValueError('请输入 HTTPS 云端入口')
    old = json.loads(path.read_text('utf-8')) if path.exists() else {}
    device_id = old.get('deviceId') or 'pc-' + uuid.uuid4().hex[:20]
    body = {'deviceId': device_id, 'name': name, 'token': old.get('deviceToken')}
    authorization = 'Basic ' + base64.b64encode((username + ':' + password).encode()).decode()
    request = urllib.request.Request(hub.rstrip('/') + '/bridge/register', json.dumps(body).encode(),
        {'Content-Type': 'application/json', 'Authorization': authorization})
    with urllib.request.urlopen(request, timeout=20) as response:
        identity = json.loads(response.read())
    config = {'mode': 'agent', 'bind': '0.0.0.0', 'port': old.get('port', 23762),
              'deviceId': device_id, 'deviceName': name, 'deviceToken': identity['token'],
              'hubUrl': hub.rstrip('/') + '/', 'account': password_record(username, password),
              'defaultCwd': str(Path.home())}
    atomic_json(path, config)
    return config


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--hub', default='https://codex.example.com/')
    args = parser.parse_args()
    print('电脑首次接入。口令仅用于认证和本机加盐校验，不保存明文。')
    name = input('设备名称（例如 家里电脑）: ').strip() or socket.gethostname()
    username = input('账号 [admin]: ').strip() or 'admin'
    password = getpass.getpass('密码: ')
    try:
        config = configure(args.hub, name, username, password)
        print('接入完成：' + config['deviceName'] + '。现在运行 启动新面板.ps1')
    except Exception as error:
        print('接入失败（未修改配置）：' + str(error))
        raise SystemExit(1)
