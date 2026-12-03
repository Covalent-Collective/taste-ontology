import copy
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import talking_head as t
import editing

class TalkingHeadTests(unittest.TestCase):
    def raw(self,segments):return {'status':'completed','source_sha256':'digest','segments':segments,'engine':'synthetic','model':'none','language':'en'}
    def segment(self,start,end,text,words):return {'start':start,'end':end,'text':text,'words':[{'start':a,'end':b,'word':w} for a,b,w in words]}
    def proposal(self,raw,span=4):return t.build_proposal(raw,footage_id='b'*16,source_sha256='digest',duration=span,caption_style={'font_family':'serif','color':'#FFEEDD'})
    def test_actual_words_and_gaps_preserve_video_mapping(self):
        raw=self.raw([self.segment(.3,1.1,'Hello world.',[(.3,.6,'Hello'),(.7,1.1,' world.')]),self.segment(2.4,3.3,'안녕하세요 오늘',[(2.4,2.8,'안녕하세요'),(3,3.3,' 오늘')])]);before=copy.deepcopy(raw)
        p=self.proposal(raw);self.assertEqual(raw,before);self.assertTrue(p['speech_aligned']);self.assertEqual(p['timing'],'asr_word_times')
        row=p['rows'][0];self.assertEqual((row['start'],row['end'],row['source_in'],row['source_out']),(0,4,0,4))
        self.assertEqual([(c['start'],c['end']) for c in row['caption_cues']],[(.3,1.1),(2.4,3.3)])
        self.assertEqual(row['caption_cues'][0]['caption_style']['font_family'],'serif');editing.caption_cues(row['caption_cues'],4)
    def test_missing_or_partial_words_explicitly_estimated(self):
        for words in [[],[(.2,.4,'partial')],[(.2,.4,'Hello'),(.4,.4,' world')]]:
            p=self.proposal(self.raw([self.segment(.2,1,'Hello world',words)]))
            self.assertFalse(p['speech_aligned']);self.assertEqual(p['timing'],'mixed_asr_estimated')
            cues=p['rows'][0]['caption_cues'];self.assertEqual(''.join(c['text'] for c in cues),'Hello world');self.assertAlmostEqual(cues[0]['start'],.2);self.assertAlmostEqual(cues[-1]['end'],1)
    def test_many_cues_split_rows_without_cutting_silence(self):
        segments=[self.segment(n*1.5+.1,n*1.5+.3,'Hi.',[(n*1.5+.1,n*1.5+.3,'Hi.')]) for n in range(65)]
        p=self.proposal(self.raw(segments),100);self.assertEqual(len(p['rows']),2)
        self.assertEqual(p['rows'][0]['end'],p['rows'][1]['start']);self.assertEqual(p['rows'][-1]['end'],100)
        for row in p['rows']:
            self.assertEqual(row['start'],row['source_in']);self.assertEqual(row['end'],row['source_out']);self.assertLessEqual(len(row['caption_cues']),60)
            editing.caption_cues(row['caption_cues'],row['end']-row['start'])
    def test_no_speech_invalid_hash_and_times(self):
        for raw in [self.raw([]),dict(self.raw([]),source_sha256='other'),self.raw([self.segment(float('nan'),1,'a',[])])]:
            with self.assertRaises(ValueError):self.proposal(raw)
    def test_adjustments_are_disclosed(self):
        p=self.proposal(self.raw([self.segment(0,1,'Hello world',[(0,.6,'Hello'),(.5,1,' world')])]))
        self.assertTrue(any('경계' in w for w in p['warnings']))
    def fixture(self,root):
        ident='a'*16;fid='b'*16;source=root/'media'/ident/('footage-'+fid)/'source.mp4';source.parent.mkdir(parents=True);source.write_bytes(b'synthetic owned video');digest=hashlib.sha256(source.read_bytes()).hexdigest()
        item={'id':ident,'script':{'adaptation':'Original draft stays'},'timeline':{'rows':[{'caption_cues':[]}]},'footage':[{'id':fid,'kind':'video','url':f'/media/{ident}/footage-{fid}/source.mp4','sha256':digest}]}
        for name in ['.venv-asr/bin/python','tools/local_asr.py']+['models/faster-whisper-small/'+n for n in ['model.bin','config.json','tokenizer.json','vocabulary.txt']]:
            p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.touch()
        s=SimpleNamespace(DATA=root,ROOT=root,LOCK=threading.RLock(),read_state=lambda:{'items':[item]},get_item=lambda state,id:item if id==ident else (_ for _ in ()).throw(ValueError('missing')),run=lambda *a:SimpleNamespace(stdout=json.dumps({'format':{'duration':'4'},'streams':[{'codec_type':'audio'},{'codec_type':'video'}]}).encode()))
        return s,item,source,digest
    def test_readonly_owned_source_and_offline_worker(self):
        with tempfile.TemporaryDirectory() as folder:
            s,item,source,digest=self.fixture(Path(folder));before=copy.deepcopy(item)
            raw=dict(self.raw([self.segment(.2,1,'Hello',[(.2,1,'Hello')])]),source_sha256=digest)
            with patch.object(t.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=json.dumps(raw).encode())) as run:
                result=t.propose(s,item['id'],{'footage_id':'b'*16,'language':'en','source_sha256':digest})
                self.assertEqual(result['source']['sha256'],digest);self.assertEqual(item,before)
                self.assertEqual(run.call_args.kwargs['timeout'],240);self.assertEqual(run.call_args.kwargs['env']['HF_HUB_OFFLINE'],'1')
            with self.assertRaises(ValueError):t.propose(s,item['id'],{'footage_id':'c'*16})
            item['footage'][0]['url']='/media/'+item['id']+'/../../private.mp4'
            with self.assertRaises(ValueError):t.propose(s,item['id'],{'footage_id':'b'*16})
    def test_no_audio_and_source_changed_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            s,item,source,digest=self.fixture(Path(folder));s.run=lambda *a:SimpleNamespace(stdout=b'{"format":{"duration":4},"streams":[{"codec_type":"video"}]}')
            with patch.object(t.subprocess,'run') as run:
                with self.assertRaisesRegex(ValueError,'오디오'):t.propose(s,item['id'],{'footage_id':'b'*16})
                run.assert_not_called()
            s.run=lambda *a:SimpleNamespace(stdout=b'{"format":{"duration":4},"streams":[{"codec_type":"audio"}]}')
            raw=dict(self.raw([self.segment(.2,1,'Hello',[(.2,1,'Hello')])]),source_sha256=digest)
            def changed(*a,**kw):source.write_bytes(b'changed');return SimpleNamespace(returncode=0,stdout=json.dumps(raw).encode())
            with patch.object(t.subprocess,'run',side_effect=changed):
                with self.assertRaisesRegex(ValueError,'바뀌'):t.propose(s,item['id'],{'footage_id':'b'*16})

class LocalAsrIntegration(unittest.TestCase):
    @unittest.skipUnless(os.environ.get('MOA_TEST_LOCAL_ASR')=='1','Explicit optional installed-model check')
    def test_synthetic_spoken_mp4_offline(self):
        import server
        with tempfile.TemporaryDirectory(prefix='moa-speaking-test-') as folder, patch.object(server,'DATA',Path(folder)):
            root=Path(folder);ident='c'*16
            server.write_state({'items':[{'id':ident,'analysis':{'video':{'duration':12,'sha256':'synthetic'}},'script':{'adaptation':'Original script'}}],'plans':[]})
            subprocess.run(['say','-v','Samantha','-r','130','-o',str(root/'voice.aiff'),'This is my own video. I am testing short captions.'],check=True,timeout=30)
            subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','color=c=navy:s=96x128:r=30','-i',str(root/'voice.aiff'),'-shortest','-c:v','libx264','-threads','1','-c:a','aac',str(root/'own.mp4')],check=True,timeout=30)
            fid=editing.attach(server,ident,(root/'own.mp4').read_bytes(),'own.mp4')['uploaded_footage_id'];before=server.read_state()
            result=t.propose(server,ident,{'footage_id':fid,'language':'en','caption_style':{'color':'#FF0000','background_opacity':0}})
            self.assertEqual(server.read_state(),before);self.assertEqual(result['timing'],'asr_word_times');self.assertTrue(result['rows'][0]['caption_cues']);self.assertIn('video',result['transcript']['text'].lower());self.assertTrue(all(c['end']>c['start'] for r in result['rows'] for c in r['caption_cues']))
            print('LOCAL_ASR_SYNTHETIC',json.dumps({'timing':result['timing'],'duration':result['source']['duration'],'text':result['transcript']['text'],'cues':[(c['start'],c['end'],c['text']) for r in result['rows'] for c in r['caption_cues']]}))
            import rendering, portable_runtime
            editing.save(server,ident,'timeline',{'rows':result['rows']})
            reopened=editing.editor(server,ident)['timeline']['rows']
            self.assertEqual(reopened[0]['caption_cues'],result['rows'][0]['caption_cues'])
            self.assertEqual(server.read_state()['items'][0]['script']['adaptation'],'Original script')
            scenes,total=rendering.validate(server,server.read_state()['items'][0]);out=root/'render';out.mkdir()
            output,_=rendering.render_files(server,scenes,out)
            cues=result['rows'][0]['caption_cues'];gap=next((a,b) for a,b in zip(cues,cues[1:]) if b['start']-a['end']>.15)
            samples=[(gap[0]['start']+gap[0]['end'])/2,(gap[0]['end']+gap[1]['start'])/2,(gap[1]['start']+gap[1]['end'])/2]
            check="""
import sys,json,subprocess
from PIL import Image
from io import BytesIO
flags=[]
for time in json.loads(sys.argv[2]):
 raw=subprocess.check_output(['ffmpeg','-v','error','-ss',str(time),'-i',sys.argv[1],'-frames:v','1','-f','image2pipe','-vcodec','png','-threads','1','-'])
 image=Image.open(BytesIO(raw)).convert('RGB')
 flags.append(any(r>150 and g<100 and b<100 for r,g,b in image.getdata()))
assert flags==[True,False,True],flags
print(json.dumps(flags))
"""
            verified=server.run([portable_runtime.renderer_python(server.ROOT),'-c',check,str(output),json.dumps(samples)],45)
            self.assertEqual(json.loads(verified.stdout),[True,False,True])


if __name__=='__main__':unittest.main()
