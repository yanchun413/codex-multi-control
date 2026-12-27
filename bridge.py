"""Codex 随行 3.0.1. Outbound-only per-computer bridge."""
import os, json, time, ctypes, threading, sys, logging, socket
from pathlib import Path
from urllib.request import Request,urlopen
from logging.handlers import RotatingFileHandler
from relay import atomic_json
from agent import Connector,Operations
root=Path(__file__).resolve().parent
data=root/'data'
hub='https://codex.example.com/'
def pair():
    from tkinter import Tk,simpledialog,messagebox
    ui=Tk()
    ui.withdraw()
    name=simpledialog.askstring('Codex 随行','电脑名称',initialvalue=socket.gethostname(),parent=ui)
    if not name: return
    code=simpledialog.askstring('Codex 随行','在 codex.example.com/manage 生成一次性配对码',parent=ui)
    if not code:return
    req=Request(hub+'bridge/pair',json.dumps({'name':name,'code':code.strip()}).encode(),{'Content-Type':'application/json'})
    try:
        with urlopen(req,timeout=20) as r: reply=json.load(r)
        cfg={'deviceId':reply['id'],'deviceName':name,'deviceToken':reply['token'],'hubUrl':hub}
        atomic_json(data/'identity.json',cfg)
        messagebox.showinfo('Codex 随行','配对成功，桥接器将在后台运行。')
        return cfg
    except Exception:
        messagebox.showerror('无法配对','请检查网络并使用新的配对码。')
    finally:ui.destroy()
def main():
    ctypes.windll.kernel32.CreateMutexW.restype=ctypes.c_void_p
    lock=ctypes.windll.kernel32.CreateMutexW(None,False,'Local\\CodexSuiXingBridge3')
    if not lock or ctypes.windll.kernel32.GetLastError()==183:return
    for key in ['data','cache','logs','updates']: (root/key).mkdir(exist_ok=True)
    os.environ.update(CODEX_BRIDGE_DATA=str(data),CODEX_BRIDGE_LOGS=str(root/'logs'))
    logging.basicConfig(level=logging.INFO,handlers=[RotatingFileHandler(root/'logs'/'service.log',maxBytes=1048576,backupCount=2,encoding='utf8')],format='%(asctime)s %(message)s')
    identity=data/'identity.json'
    cfg=json.loads(identity.read_text('utf-8-sig')) if identity.exists() else pair()
    if not cfg:return
    if cfg['hubUrl'].rstrip('/')!=hub.rstrip('/'):raise ValueError('invalid server')
    (data/'bridge.pid').write_text(str(os.getpid()))
    ops=Operations(data)
    cwd=Path(cfg.get('defaultCwd',str(Path.home())))
    if not cwd.is_absolute() or not cwd.is_dir():cwd=Path.home()
    ops.default_cwd=str(cwd)
    connector=Connector(cfg,ops,[])
    ops.start_queue(connector.stop)
    connector.start()
    status=None
    logging.info('Codex bridge 3.0.1 started')
    while not connector.stop.wait(1):
        if status!=connector.status:
            status=connector.status
            logging.info('%s',status.split('；')[0])
        if (data/'stop').exists():
            (data/'stop').unlink()
            connector.stop.set()
    (data/'bridge.pid').unlink(missing_ok=True)
if __name__=='__main__':
    try:main()
    except Exception:
        logging.exception('startup failure')
        raise
