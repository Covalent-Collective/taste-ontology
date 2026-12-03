"""Synthetic recorded voice tests; no microphone, private audio or external service."""
import io,json,math,struct,tempfile,unittest,shutil
from pathlib import Path
from unittest.mock import patch
from PIL import Image
import server as s,editing as e,rendering as r,voiceover as v,project_versions

class VoiceoverTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.old=s.DATA;s.DATA=Path(self.tmp.name);s.write_state({'items':[],'plans':[]});self.item=s.create_project({'title':'SYNTHETIC VOICE CHECK','duration':2});self.id=self.item['id']
 def tearDown(self):s.DATA=self.old;self.tmp.cleanup()
 def tone(self,ext='.wav',duration=.4):
  out=s.DATA/('tone-'+str(duration)+ext)
  codec={'.wav':'pcm_s16le','.mp3':'libmp3lame','.m4a':'aac'}[ext]
  s.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','sine=frequency=440:sample_rate=48000','-t',str(duration),'-ac','1','-c:a',codec,str(out)])
  return out.read_bytes()
 def attach(self,ext='.wav',duration=.4):
  result=v.attach(s,self.id,self.tone(ext,duration),'../recording'+ext)
  return next(a for a in result['voiceover_assets'] if a['id']==result['uploaded_voiceover_asset_id'])
 def test_formats_long_recording_and_dedup(self):
  for ext in v.FORMATS:
   asset=self.attach(ext,12)
   self.assertGreater(asset['duration'],10);self.assertEqual(asset['channels'],2);self.assertEqual(asset['sample_rate'],48000)
   result=v.attach(s,self.id,self.tone(ext,12),'again'+ext);self.assertEqual(result['uploaded_voiceover_asset_id'],asset['id'])
 def test_controls_and_owned_path(self):
  a=self.attach();item=s.get_item(s.read_state(),self.id)
  for config in ({'asset_id':'f'*16},{'asset_id':a['id'],'start':float('nan')},{'asset_id':a['id'],'start':-1},{'asset_id':a['id'],'gain':True},{'asset_id':a['id'],'gain':3},{'asset_id':a['id'],'path':'/etc/passwd'}):
   with self.assertRaises(ValueError):v.settings(item,config)
  self.assertIsNone(v.settings(item,None));self.assertIsNone(v.settings(item,{'asset_id':''}))
  with self.assertRaises(ValueError):v.asset_path(s,'f'*16,a)
  path=v.asset_path(s,self.id,a);path.unlink();outside=s.DATA/'other.wav';outside.write_bytes(b'other');path.symlink_to(outside)
  with self.assertRaises(ValueError):v.asset_path(s,self.id,a)
 def test_rejected_upload_and_atomic_cleanup(self):
  with patch.object(v,'MAX_BYTES',8),self.assertRaises(ValueError):v.attach(s,self.id,b'x'*9,'x.wav')
  with self.assertRaises(ValueError):v.attach(s,self.id,b'bad','x.m3u8')
  with self.assertRaises(ValueError):v.attach(s,self.id,b'RIFFbad','x.wav')
  with patch.object(v,'MAX_DURATION',.2),self.assertRaises(ValueError):self.attach(duration=.4)
  blob=self.tone()
  with patch.object(s,'write_state',side_effect=OSError('synthetic disk failure')),self.assertRaises(OSError):v.attach(s,self.id,blob,'x.wav')
  self.assertFalse(s.get_item(s.read_state(),self.id).get('voiceover_assets'))
  self.assertFalse(list((s.DATA/'media'/self.id).glob('voiceover-*')))
 def test_render_offset_clone_persistence_and_trim(self):
  image=io.BytesIO();Image.new('RGB',(90,160),'navy').save(image,format='PNG');footage=e.attach(s,self.id,image.getvalue(),'synthetic.png')['footage'][0]
  asset=self.attach();e.save(s,self.id,'timeline',{'rows':[{'id':'scene','start':0,'end':2,'footage_id':footage['id'],'adaptation':'My voice'}]})
  state=s.read_state();item=s.get_item(state,self.id);item['voiceover']=v.settings(item,{'asset_id':asset['id'],'start':.5,'gain':.8});s.write_state(state)
  reopened=s.get_item(s.read_state(),self.id);self.assertEqual(reopened['voiceover']['start'],.5)
  clone=project_versions.clone(s,self.id,{'title':'VOICE COPY','request_id':'voice-copy-0001'})
  ownclip=s.DATA/'own-recording.mp4';s.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=navy:s=90x160:r=30','-t','0.5','-c:v','libx264','-threads','1',str(ownclip)])
  guard_asset=e.attach(s,self.id,ownclip.read_bytes(),'own-recording.mp4')['footage'][-1]
  guarded=project_versions.clone(s,self.id,{'title':'GUARDED COPY','request_id':'voice-copy-0002','draft':{'rows':reopened['timeline']['rows'],'voiceover':reopened['voiceover'],'video_type':'headtalk','project_duration':2.5,'expected_owned_source':{'footage_id':guard_asset['id'],'sha256':guard_asset['sha256']}}})
  self.assertEqual(guarded['project']['video_type'],'headtalk');self.assertEqual(guarded['project']['duration'],2.5)
  self.assertEqual(clone['voiceover'],reopened['voiceover']);old=v.asset_path(s,self.id,asset);new=v.asset_path(s,clone['id'],clone['voiceover_assets'][0]);self.assertEqual(old.read_bytes(),new.read_bytes());self.assertNotEqual(old.stat().st_ino,new.stat().st_ino)
  scenes,total=r.validate(s,reopened);self.assertEqual(scenes[0]['voiceover']['start'],.5);folder=s.DATA/'render';folder.mkdir();video,warnings=r.render_files(s,scenes,folder)
  raw=s.run(['ffmpeg','-v','error','-i',str(video),'-f','s16le','-ac','1','-ar','16000','-']).stdout;values=struct.unpack('<'+'h'*(len(raw)//2),raw)
  def rms(a,b):
   vals=values[int(a*16000):int(b*16000)];return math.sqrt(sum(x*x for x in vals)/max(1,len(vals)))/32768
  self.assertLess(rms(.05,.35),.001);self.assertGreater(rms(.57,.82),.02);self.assertLess(rms(1.2,1.8),.001)
  probe=json.loads(s.run(['ffprobe','-v','error','-show_format','-of','json',str(video)]).stdout);self.assertLess(abs(float(probe['format']['duration'])-2),.08)
  s.run(['ffmpeg','-v','error','-i',str(video),'-f','null','-'])
  retained=Path(tempfile.gettempdir())/'moa-voiceover-proof';retained.mkdir(parents=True,exist_ok=True);shutil.copyfile(video,retained/'synthetic-voiceover.mp4');shutil.copyfile(old,retained/'synthetic-recording.wav')
  (retained/'report.json').write_text(json.dumps({'synthetic_only':True,'upload':True,'reopen':True,'clone_independent':True,'delay_seconds':.5,'rms_before':rms(.05,.35),'rms_during':rms(.57,.82),'rms_after':rms(1.2,1.8),'duration':float(probe['format']['duration']),'full_decode':True}))
  reopened['voiceover']['start']=2
  with self.assertRaises(ValueError):r.validate(s,reopened)
if __name__=='__main__':unittest.main()
