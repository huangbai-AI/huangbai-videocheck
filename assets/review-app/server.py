#!/usr/bin/env python3
"""本机视频批注服务。仅监听回环地址，飞书授权保留在本机 CLI。"""
import bisect, copy, html, json, math, mimetypes, os, re, secrets, shutil, sqlite3, subprocess, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
import xml.etree.ElementTree as ET

BASE = Path(os.environ.get('VIDEO_REVIEW_PROJECT_DIR', Path(__file__).resolve().parent)).resolve()
CONFIG = json.loads((BASE/'data/project.json').read_text())
PORT = int(os.environ.get('VIDEO_REVIEW_PORT', CONFIG.get('port', 8731)))
DOC = CONFIG['document_id']
DOC_URL = CONFIG['document_url']
ROWS = json.loads((BASE/'data/segments.json').read_text())
DURATION = ROWS[-1]['end']
STARTS = [r['start'] for r in ROWS]
TOKEN = secrets.token_urlsafe(32)
LOCK = threading.RLock()
WAKE = threading.Event()
DB = BASE/'data/comments.sqlite3'
CLI = shutil.which('lark-cli') or 'lark-cli'
HEALTH = {'connected': False, 'message': '正在连接飞书…', 'checkedAt': 0}

def connect():
    c=sqlite3.connect(DB, timeout=30); c.row_factory=sqlite3.Row; return c

def init():
    with connect() as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.execute('''CREATE TABLE IF NOT EXISTS comments (
          id TEXT PRIMARY KEY, time REAL NOT NULL, row_index INTEGER NOT NULL,
          text TEXT NOT NULL, deleted INTEGER NOT NULL DEFAULT 0,
          resolved INTEGER NOT NULL DEFAULT 0,
          version INTEGER NOT NULL DEFAULT 1, synced_version INTEGER NOT NULL DEFAULT 0,
          status TEXT NOT NULL DEFAULT 'pending', error TEXT NOT NULL DEFAULT '',
          last_synced TEXT NOT NULL DEFAULT '', remote_block TEXT NOT NULL DEFAULT '',
          attempts INTEGER NOT NULL DEFAULT 0, retry_at REAL NOT NULL DEFAULT 0,
          created_at REAL NOT NULL, updated_at REAL NOT NULL)''')
        columns = {row['name'] for row in c.execute('PRAGMA table_info(comments)')}
        if 'resolved' not in columns:
            c.execute('ALTER TABLE comments ADD COLUMN resolved INTEGER NOT NULL DEFAULT 0')
        c.execute("UPDATE comments SET status='pending' WHERE status='syncing'")

def stamp(t):
    cs=round(t*100); return f'{cs//6000:02}:{cs//100%60:02}.{cs%100:02}'

def row_at(t):
    if isinstance(t,bool) or not isinstance(t,(int,float)) or not math.isfinite(t) or t<0 or t>DURATION:
        raise ValueError('时间超出视频范围')
    return min(bisect.bisect_right(STARTS,t)-1,len(ROWS)-1)

def note_text(note):
    return f'【视频批注 {stamp(note["time"])} · {note["id"][:12]}】\n{note["text"]}'

def text_of(node):
    out=node.text or ''
    for child in node:
        out += ('\n' if child.tag=='br' else text_of(child)) + (child.tail or '')
    return out

def marker(note): return f' · {note["id"][:12]}】'

def cli(args):
    p=subprocess.run([CLI,*args,'--as','user'],capture_output=True,text=True,cwd=BASE,timeout=90,
                     env={**os.environ,'PATH':'/opt/homebrew/bin:/usr/bin:/bin:'+os.environ.get('PATH','')})
    if p.returncode:
        # Do not return raw CLI output or authorization material to the browser.
        raise RuntimeError('飞书暂未完成写入，请检查网络或飞书登录后重试')
    r=json.loads(p.stdout)
    if not r.get('ok'): raise RuntimeError('飞书未确认操作成功')
    return r['data']

def fetch():
    d=cli(['docs','+fetch','--doc',DOC,'--detail','full'])['document']
    root=ET.fromstring('<root>'+d['content']+'</root>')
    tables=root.findall('.//table')
    matching=[t for t in tables if t.findall('.//tr') and [text_of(x).strip() for x in t.findall('.//tr')[0]]==['时间段','口播内容和当前画面截图','修改意见']]
    if len(matching)!=1: raise RuntimeError('飞书表格结构已改变，已停止写入，请在聊天中让我重新对应')
    return d, matching[0].findall('./tbody/tr')

def remote_row(trs,index):
    row=ROWS[index]; target=row['time_label']
    found=[tr for tr in trs if len(tr)==3 and ''.join(tr[0].itertext()).strip()==target]
    if len(found)!=1: raise RuntimeError('未找到唯一对应时间段，已停止写入，原表内容保留')
    tr=found[0]
    spoken=text_of(tr[1]).strip()
    if spoken!=row['text'] or len(tr[1].findall('.//img'))!=1:
        raise RuntimeError('这一行的口播或截图已改变，请在聊天中让我重新对应')
    return tr

def protected_signature(trs):
    out=[]
    for tr in trs:
        cells=[]
        for cell in list(tr)[:2]:
            e=copy.deepcopy(cell)
            for n in e.iter(): n.attrib.pop('id',None)
            cells.append(ET.tostring(e,encoding='unicode'))
        out.append(cells)
    return out

def sync_note(note):
    doc,trs=fetch(); tr=remote_row(trs,note['row_index']); before=protected_signature(trs)
    cell=tr[2]; matches=[p for p in list(cell) if marker(note) in text_of(p)]
    if len(matches)>1: raise RuntimeError('发现重复批注标记，已保留现场，请在聊天中让我检查')
    found=matches[0] if matches else None
    desired='' if note['deleted'] else note_text(note)
    previous=text_of(found) if found is not None else ''
    if found is not None and previous==desired:
        return desired,found.get('id','')
    if found is not None and previous not in (note['last_synced'],desired):
        raise RuntimeError('这条批注在飞书被改过，已保留飞书改动；请在聊天中让我合并')
    if note['deleted'] and found is None: return '', ''
    payload='<p>'+html.escape(desired).replace('\n','<br/>')+'</p>'
    if found is not None:
        command='block_replace';block=found.get('id')
    elif len(cell)==1 and cell[0].tag=='p' and not ''.join(cell[0].itertext()).strip() and len(cell[0])==0:
        command='block_replace';block=cell[0].get('id')
    elif len(cell) and cell[-1].get('id'):
        command='block_insert_after';block=cell[-1].get('id')
    else: raise RuntimeError('修改意见单元格结构不支持安全写入，请在聊天中让我检查')
    # Keep all unrelated opinions byte-for-byte in their own blocks.
    other_before=[ET.tostring(p,encoding='unicode') for p in cell if p is not found and text_of(p).strip()]
    result=cli(['docs','+update','--doc',DOC,'--command',command,'--block-id',block,
                '--revision-id',str(doc['revision_id']),'--content',payload])
    if result.get('result','success')!='success' or result.get('warnings'):
        raise RuntimeError('飞书返回了部分写入结果，正在等待重新核验')
    _,aftertrs=fetch(); after=remote_row(aftertrs,note['row_index'])[2]
    if protected_signature(aftertrs)!=before: raise RuntimeError('检测到表格其他内容变化，请在聊天中让我检查')
    aftertexts=[text_of(p) for p in after]
    if any(x not in [ET.tostring(p,encoding='unicode') for p in after] for x in other_before):
        raise RuntimeError('检测到其他修改意见变化，请在聊天中让我检查')
    hits=[p for p in after if marker(note) in text_of(p)]
    if note['deleted']:
        if hits: raise RuntimeError('删除尚未在飞书确认')
        return '', ''
    if len(hits)!=1 or text_of(hits[0])!=desired:
        raise RuntimeError('批注尚未在飞书核验成功，稍后会重试')
    return desired,hits[0].get('id','')

def worker():
    try:
        fetch(); HEALTH.update(connected=True,message='飞书已连接',checkedAt=time.time())
    except Exception as e: HEALTH.update(connected=False,message=str(e),checkedAt=time.time())
    while True:
        with LOCK,connect() as c:
            raw=c.execute("SELECT * FROM comments WHERE version>synced_version AND retry_at<=? ORDER BY updated_at LIMIT 1",(time.time(),)).fetchone()
            note=dict(raw) if raw else None
            if note: c.execute("UPDATE comments SET status='syncing' WHERE id=?",(note['id'],))
        if not note:
            WAKE.wait(2);WAKE.clear();continue
        try:
            text,block=sync_note(note)
            with LOCK,connect() as c:
                c.execute("UPDATE comments SET synced_version=?,last_synced=?,remote_block=?,status=CASE WHEN version=? THEN 'synced' ELSE 'pending' END,error='',attempts=0,retry_at=0 WHERE id=?",(note['version'],text,block,note['version'],note['id']))
            HEALTH.update(connected=True,message='飞书已连接',checkedAt=time.time())
        except Exception as e:
            error=str(e) if isinstance(e,RuntimeError) else '连接暂时中断，批注已保存在本机，稍后自动重试'
            with LOCK,connect() as c:
                c.execute("UPDATE comments SET status=CASE WHEN version=? THEN 'error' ELSE 'pending' END,error=?,attempts=attempts+1,retry_at=? WHERE id=?",(note['version'],error,time.time()+min(300,10*2**min(note['attempts'],5)),note['id']))
            HEALTH.update(connected=False,message='有批注等待同步',checkedAt=time.time())

def state():
    with LOCK,connect() as c: notes=[dict(x) for x in c.execute('SELECT * FROM comments ORDER BY time,created_at')]
    return {'title':CONFIG['title'],'projectId':CONFIG['project_id'],'duration':DURATION,'documentUrl':DOC_URL,'csrf':TOKEN,
            'segments':[{k:v for k,v in r.items() if k in ('start','end','text','time_label')} for r in ROWS],
            'comments':notes,'health':dict(HEALTH)}

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def json(self,obj,status=200):
        b=json.dumps(obj,ensure_ascii=False).encode();self.send_response(status)
        self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff');self.send_header('Content-Length',len(b));self.end_headers();self.wfile.write(b)
    def host_ok(self):
        return self.headers.get('Host') in (f'127.0.0.1:{PORT}',f'localhost:{PORT}')
    def do_GET(self):
        if not self.host_ok():return self.json({'error':'地址不匹配'},403)
        path=urlparse(self.path).path
        if path=='/api/state':return self.json(state())
        if path=='/api/export':
            data=state();data.pop('csrf');return self.json(data)
        routes={'/':BASE/'static/index.html','/app.js':BASE/'static/app.js','/style.css':BASE/'static/style.css','/video.mp4':BASE/'media/video.mp4','/poster.jpg':BASE/'media/poster.jpg'}
        if path not in routes:return self.json({'error':'未找到'},404)
        f=routes[path]
        if not f.exists():return self.json({'error':'视频正在准备，请稍后刷新'},503)
        size=f.stat().st_size;start,end=0,size-1;partial=False
        range_=self.headers.get('Range')
        if range_:
            m=re.fullmatch(r'bytes=(\d*)-(\d*)',range_)
            if not m or not any(m.groups()):return self.range_error(size)
            if m[1]:start=int(m[1]);end=min(int(m[2]),size-1) if m[2] else size-1
            else:start=max(0,size-int(m[2]))
            if start>=size or start>end:return self.range_error(size)
            partial=True
        self.send_response(206 if partial else 200)
        self.send_header('Content-Type',mimetypes.guess_type(f)[0] or 'application/octet-stream')
        self.send_header('Content-Length',end-start+1);self.send_header('Accept-Ranges','bytes')
        self.send_header('Cache-Control','no-cache');self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        if partial:self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
        self.end_headers()
        try:
            with f.open('rb') as stream:
                stream.seek(start);remaining=end-start+1
                while remaining:
                    b=stream.read(min(262144,remaining))
                    if not b:break
                    self.wfile.write(b);remaining-=len(b)
        except (BrokenPipeError,ConnectionResetError):pass
    def range_error(self,size):
        self.send_response(416);self.send_header('Content-Range',f'bytes */{size}');self.send_header('Content-Length','0');self.end_headers()
    def do_POST(self):
        origin=self.headers.get('Origin')
        if not self.host_ok() or self.headers.get('X-Review-Token')!=TOKEN or (origin and origin not in (f'http://127.0.0.1:{PORT}',f'http://localhost:{PORT}')):
            return self.json({'error':'请求来源未通过验证，请刷新页面'},403)
        try:
            length=int(self.headers.get('Content-Length',0))
            if not 0<length<=64000:raise ValueError('请求过大或为空')
            body=json.loads(self.rfile.read(length));path=urlparse(self.path).path;now=time.time()
            with LOCK,connect() as c:
                if path=='/api/comments':
                    ident=body.get('id') or uuid.uuid4().hex
                    if not isinstance(ident,str) or not re.fullmatch('[a-f0-9]{32}',ident):raise ValueError('批注编号无效')
                    text=body.get('text','')
                    if not isinstance(text,str) or not 1<=len(text.strip())<=4000:raise ValueError('请输入 1–4000 字的修改意见')
                    text=text.strip();old=c.execute('SELECT * FROM comments WHERE id=?',(ident,)).fetchone()
                    if old:
                        if body.get('version') is None and old['text']==text and old['time']==body.get('time') and not old['deleted']:
                            return self.json({'ok':True})
                        if body.get('version')!=old['version']:raise ValueError('这条批注已在其他页面更新，请刷新后再编辑')
                        c.execute("UPDATE comments SET text=?,deleted=0,version=version+1,status='pending',error='',attempts=0,retry_at=0,updated_at=? WHERE id=?",(text,now,ident))
                    else:
                        t=body.get('time');idx=row_at(t)
                        c.execute('INSERT INTO comments (id,time,row_index,text,created_at,updated_at) VALUES (?,?,?,?,?,?)',(ident,t,idx,text,now,now))
                elif path == '/api/status':
                    old = c.execute('SELECT * FROM comments WHERE id=? AND deleted=0', (body.get('id'),)).fetchone()
                    if not old:
                        return self.json({'error': '未找到批注'}, 404)
                    resolved = body.get('resolved')
                    if type(resolved) is not bool:
                        raise ValueError('请选择修改状态')
                    if body.get('version') != old['version']:
                        return self.json({'error': '批注已更新，请刷新后再设置状态'}, 409)
                    # Review status is local metadata, independent of the Feishu text sync queue.
                    c.execute('UPDATE comments SET resolved=? WHERE id=?', (int(resolved), old['id']))
                    note = dict(old)
                    note['resolved'] = resolved
                    c.commit()
                    return self.json({'ok': True, 'note': note})
                elif path=='/api/delete':
                    old=c.execute('SELECT * FROM comments WHERE id=?',(body.get('id'),)).fetchone()
                    if not old:raise ValueError('未找到批注')
                    if body.get('version')!=old['version']:raise ValueError('批注已更新，请刷新后再删除')
                    c.execute("UPDATE comments SET deleted=1,version=version+1,status='pending',error='',attempts=0,retry_at=0,updated_at=? WHERE id=?",(now,body['id']))
                elif path=='/api/retry':
                    c.execute("UPDATE comments SET retry_at=0,status='pending',error='' WHERE version>synced_version")
                else:return self.json({'error':'未找到'},404)
            WAKE.set();self.json({'ok':True})
        except (ValueError,TypeError,json.JSONDecodeError) as e:self.json({'error':str(e)},400)
        except Exception:self.json({'error':'本地保存失败，请保留输入并重试'},500)

if __name__=='__main__':
    # Bind before starting the worker, so a second launch cannot write concurrently.
    httpd=ThreadingHTTPServer(('127.0.0.1',PORT),Handler)
    init();threading.Thread(target=worker,daemon=True).start()
    print(f'视频批注已启动：http://127.0.0.1:{PORT}',flush=True)
    httpd.serve_forever()
