"""虚构样例；不读取私人视频，不调用真实飞书。"""
import copy
import importlib.util
import json
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]

def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
builder=load('review_builder',ROOT/'scripts/create_review.py')

def sample():
    return {'project_id':'unit-test','document_id':'TestDocument','document_url':'https://example.feishu.cn/docx/TestDocument','title':'测试视频','port':18731}

def rows():return [{'start':0,'end':1.5,'text':'第一句','time_label':'00:00.00–00:01.50'},{'start':1.5,'end':3,'text':'第二句','time_label':'00:01.50–00:03.00'}]

def table():
    trs=[]
    for i,r in enumerate(rows()):
        trs.append(f'<tr><td><p>{r["time_label"]}</p></td><td><p>{r["text"]}</p><img src="image{i}"/></td><td><p id="manual{i}">已有意见</p></td></tr>')
    return '<table><thead><tr>'+''.join(f'<th><p>{x}</p></th>' for x in builder.HEADERS)+'</tr></thead><tbody>'+''.join(trs)+'</tbody></table>'

class BuilderTests(unittest.TestCase):
    def test_row_validation_and_data_minimization(self):
        source=rows();source[0]['screenshot']='private/local/path.jpg'
        result=builder.validate_rows(source,3)
        self.assertNotIn('screenshot',result[0]);self.assertEqual(builder.bind_table(result,table())[0]['time_label'],'00:00.00–00:01.50')
        for key,value in [('start',True),('end',float('nan')),('end',-1),('start',.5)]:
            bad=rows();bad[0][key]=value
            with self.assertRaises(ValueError):builder.validate_rows(bad,3)
        with self.assertRaises(ValueError):builder.validate_rows(rows(),7)
    def test_document_target_validation(self):
        self.assertEqual(builder.document_url('https://example.feishu.cn/docx/TestDocument#anchor')[0],'TestDocument')
        for url in ['https://feishu.cn.evil.example/docx/Test','http://example.feishu.cn/docx/Test','https://secret@example.feishu.cn/docx/Test','https://example.feishu.cn/wiki/Test']:
            with self.assertRaises(ValueError):builder.document_url(url)
    def test_document_mismatch(self):
        for content in [table().replace('第一句','其他口播'),table().replace('00:01.50','00:01.80'),table().replace('<img src="image0"/>','')]:
            with self.assertRaises(ValueError):builder.bind_table(rows(),content)
        self.assertEqual(builder.time_range('01:02:03.40 — 01:02:05.00'),(3723.4,3725))

class SyncTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.dir=Path(self.temp.name);(self.dir/'data').mkdir()
        (self.dir/'data/project.json').write_text(json.dumps(sample()));(self.dir/'data/segments.json').write_text(json.dumps(rows()))
        with patch.dict(os.environ,{'VIDEO_REVIEW_PROJECT_DIR':str(self.dir)}):self.s=load('review_server',ROOT/'assets/review-app/server.py')
    def tearDown(self):self.temp.cleanup()
    def test_time_boundaries(self):
        s=self.s
        for t,i in [(0,0),(1.499,0),(1.5,1),(3,1)]:self.assertEqual(s.row_at(t),i)
        for t in [-1,float('nan'),float('inf'),4,True]:
            with self.assertRaises(ValueError):s.row_at(t)
    def test_safe_sync_and_conflicts(self):
        s=self.s;trs=ET.fromstring(table()).findall('./tbody/tr');before=s.protected_signature(trs)
        s.fetch=lambda:({'revision_id':1},copy.deepcopy(trs))
        def cli(args):
            cmd=args[args.index('--command')+1];block=args[args.index('--block-id')+1]
            new=ET.fromstring(args[args.index('--content')+1]);new.set('id','owned-note')
            for tr in trs:
                for idx,old in enumerate(tr[2]):
                    if old.get('id')==block:
                        if cmd=='block_insert_after':tr[2].insert(idx+1,new)
                        else:tr[2].remove(old);tr[2].insert(idx,new)
                        return {'result':'success'}
            self.fail('block missing')
        s.cli=cli
        n={'id':'a'*32,'time':.2,'row_index':0,'text':'第一条\n第二行 <b>','deleted':0,'last_synced':''}
        saved,_=s.sync_note(n);self.assertEqual(len(trs[0][2]),2)
        s.sync_note(n);self.assertEqual(len(trs[0][2]),2)
        n['last_synced']=saved;n['text']='编辑后';saved,_=s.sync_note(n)
        self.assertIn('编辑后',s.text_of(trs[0][2][1]))
        n['last_synced']=saved;trs[0][2][1].append(ET.fromstring('<span>外部编辑</span>'))
        with self.assertRaises(RuntimeError):s.sync_note(n)
        trs[0][2][1].remove(trs[0][2][1][-1]);n['deleted']=1;s.sync_note(n)
        self.assertEqual(s.text_of(trs[0][2][0]),'已有意见');self.assertEqual(s.text_of(trs[0][2][1]),'')
        self.assertEqual(s.protected_signature(trs),before)
    def test_runtime_survives_restart(self):
        s=self.s;s.init()
        with s.connect() as c:c.execute('INSERT INTO comments (id,time,row_index,text,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)',('a'*32,.2,0,'已保存','syncing',1,1))
        s.init();n=s.state()['comments'][0]
        self.assertEqual(n['text'],'已保存');self.assertEqual(n['status'],'pending')

if __name__=='__main__':unittest.main()
