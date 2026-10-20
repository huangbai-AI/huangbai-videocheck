#!/usr/bin/env python3
"""生成独立的本机视频批注网站；只读验证飞书，不写入测试意见。"""
import argparse
import json
import math
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from urllib.parse import urlparse
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
HEADERS = ['时间段','口播内容和当前画面截图','修改意见']

def run_json(args):
    p=subprocess.run(args,capture_output=True,text=True,timeout=120)
    if p.returncode:
        raise ValueError('命令未成功：'+args[0]+'；请检查工具、登录和文件权限')
    return json.loads(p.stdout)

def document_url(value):
    u=urlparse(value)
    host=(u.hostname or '').lower()
    if u.scheme!='https' or u.username or u.password or u.port or not any(host==d or host.endswith('.'+d) for d in ('feishu.cn','larksuite.com')):
        raise ValueError('请提供飞书或 Lark 的 HTTPS Docx 文档链接')
    m=re.fullmatch(r'/docx/([A-Za-z0-9]+)(?:/)?',u.path)
    if not m:raise ValueError('请提供实际 Docx 链接；知识库链接需先解析为 Docx')
    return m[1],f'https://{host}/docx/{m[1]}'

def text_of(node):
    result=node.text or ''
    for child in node:
        result+= ('\n' if child.tag=='br' else text_of(child))+(child.tail or '')
    return result

def parse_time(value):
    if not re.fullmatch(r'\d+:\d{2}(?::\d{2})?(?:\.\d+)?',value.strip()):raise ValueError('无法识别表格时间：'+value)
    parts=[float(x) for x in value.strip().split(':')]
    if any(x>=60 for x in parts[1:]):raise ValueError('无效时间：'+value)
    return sum(x*60**i for i,x in enumerate(reversed(parts)))

def time_range(label):
    parts=re.split(r'\s*[–—−~～至-]\s*',label)
    if len(parts)!=2:raise ValueError('无法识别表格时间段：'+label)
    return tuple(parse_time(x) for x in parts)

def validate_rows(raw,duration):
    if not isinstance(raw,list) or not raw:raise ValueError('分段文件必须是非空数组')
    rows=[];previous=0
    for i,r in enumerate(raw):
        if not isinstance(r,dict):raise ValueError('分段必须是对象')
        a,b=r.get('start'),r.get('end')
        if any(isinstance(t,bool) or not isinstance(t,(int,float)) or not math.isfinite(t) for t in (a,b)):
            raise ValueError('每行 start、end 必须是有限秒数')
        if a<0 or b<=a or abs(a-previous)>.015:raise ValueError(f'第 {i+1} 行时间不连续或无效')
        if not isinstance(r.get('text'),str) or not r['text'].strip():raise ValueError('每行必须包含口播或画面说明 text')
        # Normalize only round-off gaps; never distribute timestamps by text length.
        rows.append({'start':previous,'end':b,'text':r['text']});previous=b
    if abs(previous-duration)>.05:raise ValueError('分段结束时间与视频时长不符')
    rows[-1]['end']=duration
    return rows

def bind_table(rows,content):
    root=ET.fromstring('<root>'+content+'</root>')
    matches=[]
    for table in root.findall('.//table'):
        trs=table.findall('.//tr')
        if trs and [text_of(c).strip() for c in trs[0]]==HEADERS:matches.append(table)
    if len(matches)!=1:raise ValueError('文档必须有且仅有一张对应的三列表格')
    trs=matches[0].findall('./tbody/tr')
    if len(trs)!=len(rows):raise ValueError('飞书表格行数与分段文件不符')
    seen=set()
    for i,(row,tr) in enumerate(zip(rows,trs)):
        if len(tr)!=3:raise ValueError('表格存在合并单元格或额外列')
        label=text_of(tr[0]).strip();a,b=time_range(label)
        if label in seen:raise ValueError('时间段重复，不能唯一匹配')
        seen.add(label)
        if abs(a-row['start'])>.015 or abs(b-row['end'])>.05:raise ValueError(f'第 {i+1} 行时间与飞书不一致')
        if text_of(tr[1]).strip()!=row['text'] or len(tr[1].findall('.//img'))!=1:
            raise ValueError(f'第 {i+1} 行口播或截图与飞书不一致')
        row['time_label']=label
    return rows

def generate(args):
    video=args.video.expanduser().resolve();dest=args.output.expanduser().resolve()
    if not video.is_file():raise ValueError('视频不存在')
    if dest.exists():raise ValueError('输出目录已存在；请复用已有网站或选择新目录，避免覆盖批注')
    if dest==ROOT or ROOT in dest.parents:raise ValueError('请把含视频和批注的网站生成到技能仓库之外')
    if not 1024<=args.port<=65535:raise ValueError('端口需在 1024–65535 之间')
    for cmd in ('ffmpeg','ffprobe','lark-cli'):
        if not shutil.which(cmd):raise ValueError('缺少 '+cmd+'，请先补齐网站生成与同步工具')
    token,url=document_url(args.document)
    probe=run_json(['ffprobe','-v','error','-show_entries','format=duration:stream=codec_type','-of','json',str(video)])
    duration=float(probe['format']['duration'])
    if not math.isfinite(duration) or duration<=0 or not any(x.get('codec_type')=='video' for x in probe['streams']):raise ValueError('输入不包含有效视频')
    rows=validate_rows(json.loads(args.segments.read_text()),duration)
    # Fetch before generating media so a mismatched document fails without producing a misleading app.
    reply=run_json(['lark-cli','docs','+fetch','--as','user','--doc',url,'--detail','full'])
    if not reply.get('ok'):raise ValueError('无法读取飞书文档')
    rows=bind_table(rows,reply['data']['document']['content'])
    title=args.title or video.stem
    dest.mkdir(parents=True)
    shutil.copytree(ROOT/'assets/review-app',dest,dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    (dest/'media').mkdir();(dest/'data').mkdir()
    config={'project_id':uuid.uuid4().hex,'title':title,'document_id':token,'document_url':url,'port':args.port}
    (dest/'data/project.json').write_text(json.dumps(config,ensure_ascii=False,indent=2))
    (dest/'data/segments.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2))
    # Fit both horizontal and vertical sources; keep their aspect ratio and original time axis.
    scale="scale=w='min(1280,iw)':h='min(1280,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1"
    result=subprocess.run(['ffmpeg','-v','error','-nostdin','-i',str(video),'-map','0:v:0','-map','0:a:0?',
        '-vf',scale,'-c:v','libx264','-preset','fast','-crf','23','-pix_fmt','yuv420p','-c:a','aac','-b:a','128k',
        '-movflags','+faststart',str(dest/'media/video.mp4')],capture_output=True,text=True)
    if result.returncode:raise ValueError('预览视频转换失败；已保留输出目录供检查，不会改动原片')
    subprocess.run(['ffmpeg','-v','error','-nostdin','-i',str(dest/'media/video.mp4'),'-frames:v','1','-q:v','2',str(dest/'media/poster.jpg')],check=True,capture_output=True)
    check=run_json(['ffprobe','-v','error','-show_entries','format=duration:stream=codec_type','-of','json',str(dest/'media/video.mp4')])
    if abs(float(check['format']['duration'])-duration)>.1:raise ValueError('预览与原片时长不一致，请检查后再启动')
    if any(x['codec_type']=='audio' for x in probe['streams']) and not any(x['codec_type']=='audio' for x in check['streams']):raise ValueError('预览音轨缺失，请检查后再启动')
    (dest/'启动逐帧.command').write_text('''#!/bin/zsh
cd "${0:A:h}"
export PATH="/opt/homebrew/bin:/usr/bin:/bin:$PATH"
python3 launch.py
''')
    (dest/'启动逐帧.command').chmod(0o755)
    print(json.dumps({'directory':str(dest),'url':f'http://127.0.0.1:{args.port}','rows':len(rows),'document_url':url,'next':'在输出目录运行 python3 launch.py；同步只在用户提交批注后发生'},ensure_ascii=False,indent=2))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--video',type=Path,required=True);p.add_argument('--segments',type=Path,required=True)
    p.add_argument('--document',required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--title');p.add_argument('--port',type=int,default=8731)
    args=p.parse_args()
    try:generate(args)
    except (ValueError,OSError,KeyError,ET.ParseError,subprocess.SubprocessError) as e:
        print('未完成：'+str(e),file=sys.stderr);return 1
    return 0
if __name__=='__main__':sys.exit(main())
