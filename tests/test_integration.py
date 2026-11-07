"""用临时视频及本机假飞书运行完整网站，不访问外部服务。"""
import json,os,shutil,socket,subprocess,sys,tempfile,time,unittest,urllib.request,uuid
from pathlib import Path
from test_review import ROOT,rows,table

FAKE_CLI='''#!/usr/bin/env python3
import os,json,sys,uuid,xml.etree.ElementTree as E
from pathlib import Path
p=Path(os.environ['FAKE_REVIEW_DOCUMENT']);d=json.loads(p.read_text());args=sys.argv
if '+fetch' in args:
 print(json.dumps({'ok':True,'data':{'document':d}}));sys.exit(0)
if '+update' not in args:sys.exit(1)
root=E.fromstring(d['content']);block=args[args.index('--block-id')+1];command=args[args.index('--command')+1]
if int(args[args.index('--revision-id')+1])!=d['revision_id']:sys.exit(1)
for parent in root.iter():
 for i,child in enumerate(parent):
  if child.get('id')==block:
   new=E.fromstring(args[args.index('--content')+1]);new.set('id',uuid.uuid4().hex)
   if command=='block_replace':parent.remove(child);parent.insert(i,new)
   elif command=='block_insert_after':parent.insert(i+1,new)
   else:sys.exit(1)
   d['content']=E.tostring(root,encoding='unicode');d['revision_id']+=1;p.write_text(json.dumps(d))
   print(json.dumps({'ok':True,'data':{'result':'success'}}));sys.exit(0)
sys.exit(1)
'''

@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'需要 ffmpeg 和 ffprobe')
class Integration(unittest.TestCase):
 def test_generate_play_sync_restart(self):
  with tempfile.TemporaryDirectory() as td:
   base=Path(td);bin_=base/'bin';bin_.mkdir();fake=bin_/'lark-cli';fake.write_text(FAKE_CLI);fake.chmod(0o755)
   remote=base/'document.json';remote.write_text(json.dumps({'revision_id':1,'content':table()}))
   env={**os.environ,'PATH':str(bin_)+os.pathsep+os.environ['PATH'],'FAKE_REVIEW_DOCUMENT':str(remote)}
   source=base/'example.mp4'
   subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=olive:s=160x90:r=15:d=3','-f','lavfi','-i','sine=frequency=440:duration=3','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac','-shortest',str(source)],check=True)
   segments=base/'rows.json';segments.write_text(json.dumps(rows(),ensure_ascii=False))
   with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
   output=base/'project'
   cmd=[sys.executable,str(ROOT/'scripts/create_review.py'),'--video',str(source),'--segments',str(segments),'--document','https://example.feishu.cn/docx/TestDocument','--output',str(output),'--title','虚构横屏样例','--port',str(port)]
   result=subprocess.run(cmd,env=env,capture_output=True,text=True)
   self.assertEqual(result.returncode,0,result.stderr)
   self.assertNotEqual(subprocess.run(cmd,env=env,capture_output=True).returncode,0,'不可覆盖已生成的项目')
   info=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','stream=width,height,codec_type','-of','json',str(output/'media/video.mp4')]))
   self.assertEqual(info['streams'][0]['width']/info['streams'][0]['height'],160/90)
   self.assertTrue(any(s['codec_type']=='audio' for s in info['streams']))
   url=f'http://127.0.0.1:{port}'
   proc=None
   def start():
    nonlocal proc
    proc=subprocess.Popen([sys.executable,str(output/'server.py')],cwd=output,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    for _ in range(100):
     try:return state()
     except Exception:time.sleep(.05)
    self.fail('本机网站未启动')
   def state():
    with urllib.request.urlopen(url+'/api/state',timeout=3) as r:return json.load(r)
   def post(path,body):
    req=urllib.request.Request(url+path,data=json.dumps(body).encode(),headers={'Content-Type':'application/json','X-Review-Token':state()['csrf']})
    with urllib.request.urlopen(req,timeout=3) as r:return json.load(r)
   def synced(ident):
    for _ in range(100):
     note=next(n for n in state()['comments'] if n['id']==ident)
     if note['status']=='error':self.fail(note['error'])
     if note['version']==note['synced_version']:return note
     time.sleep(.1)
    self.fail('同步未完成')
   try:
    s=start();self.assertEqual(s['title'],'虚构横屏样例');self.assertEqual(s['segments'][1]['start'],1.5)
    req=urllib.request.Request(url+'/video.mp4',headers={'Range':'bytes=100-199'})
    with urllib.request.urlopen(req) as r:self.assertEqual(r.status,206);self.assertEqual(len(r.read()),100)
    ident=uuid.uuid4().hex;body={'id':ident,'time':1.5,'text':'测试批注 <原样>\n第二行'}
    post('/api/comments',body);note=synced(ident);self.assertEqual(note['row_index'],1)
    self.assertEqual(note['resolved'],0)
    revision=json.loads(remote.read_text())['revision_id']
    result=post('/api/status',{'id':ident,'version':note['version'],'resolved':True})
    self.assertTrue(result['note']['resolved'])
    self.assertEqual(json.loads(remote.read_text())['revision_id'],revision)
    post('/api/comments',body);self.assertEqual(len(state()['comments']),1)
    post('/api/comments',{'id':ident,'version':note['version'],'text':'更新意见'});note=synced(ident)
    proc.terminate();proc.wait(timeout=10);start();self.assertEqual(state()['comments'][0]['text'],'更新意见')
    self.assertTrue(state()['comments'][0]['resolved'])
    post('/api/status',{'id':ident,'version':note['version'],'resolved':False})
    self.assertFalse(state()['comments'][0]['resolved'])
    post('/api/delete',{'id':ident,'version':note['version']});synced(ident)
    final=json.loads(remote.read_text())['content']
    self.assertNotIn('视频批注',final);self.assertEqual(final.count('已有意见'),2)
    self.assertIn('image0',final);self.assertIn('image1',final)
   finally:
    if proc:proc.terminate();proc.wait(timeout=10)

if __name__=='__main__':unittest.main()
