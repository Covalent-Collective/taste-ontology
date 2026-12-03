import copy
import unittest
import caption_timing as c
import editing

class CaptionTimingTests(unittest.TestCase):
    def row(self,text,span=8):
        return {'id':'scene','start':12,'end':12+span,'adaptation':text,'caption_style':{'font_family':'serif','font_size':6},'visual_motion':'slow_zoom','caption_animation':'fade','sound_effect':'whoosh'}
    def assert_valid(self,row):
        cues=row['caption_cues'];span=row['end']-row['start']
        self.assertEqual(''.join(x['text'] for x in cues),row['adaptation'])
        self.assertEqual(cues[0]['start'],0);self.assertEqual(cues[-1]['end'],span)
        for n,x in enumerate(cues):
            self.assertGreater(x['end'],x['start']);self.assertLessEqual(x['end'],span)
            if n:self.assertEqual(x['start'],cues[n-1]['end'])
        editing.caption_cues(cues,span)
    def test_korean_english_mixed_lossless_and_style(self):
        for text in ['  오늘은 내 취향과 목표를 다시 돌아보려고 해요.  조금씩 기록합니다!\n','These are my favourite memories, and I want to share them today.','내 first project는 오늘부터! 작은 things를 기록해요.','카페에서 cafe\u0301를 마시고 👩\u200d💻와 기록합니다.']:
            original=self.row(text);before=copy.deepcopy(original);result=c.plan([original]);row=result['rows'][0]
            self.assert_valid(row);self.assertEqual(original,before);self.assertGreater(len(row['caption_cues']),1)
            for key in ('visual_motion','caption_animation','sound_effect'):self.assertEqual(row[key],original[key])
            self.assertTrue(all(x['caption_style']==original['caption_style'] for x in row['caption_cues']))
            row['caption_cues'][0]['caption_style']['font_size']=9;self.assertEqual(original['caption_style']['font_size'],6)
            self.assertFalse(result['speech_aligned']);self.assertTrue(result['warnings'])
    def test_preserve_explicit_manual_and_empty_cues(self):
        for cues in [[],[{'start':.2,'end':.9,'text':'직접 쓴 자막','caption_style':{'color':'#FF0000'}}]]:
            row=self.row('새 대본');row['caption_cues']=cues;before=copy.deepcopy(row)
            result=c.plan([row]);self.assertEqual(result['rows'][0],before);self.assertEqual(result['preserved_indices'],[0]);self.assertEqual(result['generated_indices'],[])
            result=c.plan([row],replace_existing=True);self.assertEqual(result['generated_indices'],[0]);self.assert_valid(result['rows'][0])
    def test_short_duration_does_not_drop_text_or_zero_intervals(self):
        for span in [.001,.1,.6,1.0]:
            row=c.plan([self.row('짧은 장면에 너무 많은 문장이 들어가도 모든 글자와 문장 부호를 보존해야 합니다!',span)])['rows'][0]
            self.assert_valid(row)
    def test_long_words_and_limit(self):
        for text in ['supercalifragilisticexpialidocious'*4,'가'*100,'word '*800]:
            result=c.plan([self.row(text,120)]);row=result['rows'][0];self.assert_valid(row)
            self.assertLessEqual(len(row['caption_cues']),60);self.assertTrue(result['warnings'])
    def test_relative_proportional_times(self):
        row=c.plan([self.row('Short. This sentence is longer.',6)])['rows'][0];self.assert_valid(row)
        cues=row['caption_cues'];self.assertGreater(len(cues),1)
        self.assertLess(cues[0]['end']-cues[0]['start'],cues[1]['end']-cues[1]['start'])
    def test_empty_and_invalid(self):
        row=self.row(' \n');self.assertEqual(c.plan([row])['rows'],[row])
        for value in [None,{},[self.row('x',0)],[dict(self.row('x'),end=float('nan'))],[dict(self.row('x'),adaptation=3)],[dict(self.row('x'),caption_cues={})]]:
            with self.assertRaises(ValueError):c.plan(value)

class CaptionTimingRenderTests(unittest.TestCase):
    def test_generated_cues_save_reopen_and_render_sequentially(self):
        import json, shutil, tempfile
        from pathlib import Path
        from unittest.mock import patch
        import server as server
        import rendering
        import portable_runtime
        if not shutil.which('ffmpeg'): self.skipTest('FFmpeg unavailable')
        with tempfile.TemporaryDirectory(prefix='moa-caption-timing-') as folder, patch.object(server,'DATA',Path(folder)):
            ident='c'*16
            server.write_state({'items':[{'id':ident,'analysis':{'video':{'duration':1.6,'sha256':'synthetic'}}}],'plans':[]})
            photo=Path(folder)/'background.png'
            server.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','color=c=navy:s=96x128','-frames:v','1','-threads','1',str(photo)],30)
            asset=editing.attach(server,ident,photo.read_bytes(),'background.png')['footage'][-1]
            row={'id':'scene','start':0,'end':1.6,'adaptation':'IIIIIIIIIIIIIIIIIIII MMMMMMMMMMMMMMMMMMMM','footage_id':asset['id'],'caption_style':dict(editing.CAPTION_DEFAULTS,font_size=4,color='#FF0000',background_opacity=0,position_y=50)}
            result=c.plan([row]);self.assertEqual(len(result['rows'][0]['caption_cues']),2)
            editing.save(server,ident,'timeline',{'rows':result['rows']})
            reopened=editing.editor(server,ident)['timeline']['rows'][0]
            self.assertEqual([x['text'] for x in reopened['caption_cues']],[x['text'] for x in result['rows'][0]['caption_cues']])
            item=server.read_state()['items'][0];scenes,total=rendering.validate(server,item)
            output_dir=Path(folder)/'render';output_dir.mkdir()
            output,warnings=rendering.render_files(server,scenes,output_dir)
            self.assertEqual(warnings,[])
            # Different glyph widths distinguish the first and second cue in actual MP4 pixels.
            check="""
import subprocess,sys,json
from PIL import Image
from io import BytesIO
boxes=[]
for t in (.3,1.1):
 raw=subprocess.check_output(['ffmpeg','-v','error','-ss',str(t),'-i',sys.argv[1],'-frames:v','1','-f','image2pipe','-vcodec','png','-threads','1','-'])
 image=Image.open(BytesIO(raw)).convert('RGB');mask=Image.new('L',image.size)
 mask.putdata([255 if r>150 and g<100 and b<100 else 0 for r,g,b in image.getdata()]);boxes.append(mask.getbbox())
assert all(boxes),boxes
assert boxes[1][2]-boxes[1][0] > 1.5*(boxes[0][2]-boxes[0][0]),boxes
print(json.dumps(boxes))
"""
            verified=server.run([portable_runtime.renderer_python(server.ROOT),'-c',check,str(output)],45)
            self.assertEqual(len(json.loads(verified.stdout)),2)

if __name__=='__main__':unittest.main()
