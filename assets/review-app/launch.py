#!/usr/bin/env python3
"""后台启动本项目；优先使用 Ego Lite，其他浏览器由用户自行打开链接。"""
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
BASE=Path(__file__).resolve().parent
CONFIG=json.loads((BASE/'data/project.json').read_text())
URL=f'http://127.0.0.1:{CONFIG["port"]}'

def running():
    try:
        with urllib.request.urlopen(URL+'/api/state',timeout=2) as r:state=json.load(r)
    except Exception:return False
    if state.get('projectId')!=CONFIG['project_id']:
        raise SystemExit('该端口已被另一个项目占用，请为此项目选择其他端口。')
    return True

if __name__=='__main__':
    if not running():
        with (BASE/'data/server.log').open('a') as log:
            proc=subprocess.Popen([sys.executable,str(BASE/'server.py')],cwd=BASE,stdin=subprocess.DEVNULL,
                stdout=log,stderr=log,start_new_session=True)
        for _ in range(50):
            if running():break
            if proc.poll() is not None:raise SystemExit('启动失败，请查看 data/server.log')
            time.sleep(.2)
        else:raise SystemExit('服务启动较慢，请查看 data/server.log 后重试')
    print('打开视频批注：'+URL)
    if sys.platform=='darwin':
        candidates=[Path('/Applications/ego lite.app'),Path.home()/'Applications/ego lite.app']
        app=next((p for p in candidates if p.exists()),None)
        if app:subprocess.run(['open','-a',str(app),URL],check=True)
