import copy,json,shutil,subprocess,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch
import sound_assets as a
class Store:
    LOCK=threading.RLock()
    ROOT=Path(__file__).resolve().parents[1]
    def __init__(self,path):
        self.DATA=Path(path);self.state={'items':[{'id':'0123456789abcdef','analysis':{'video':{'duration':2}},'timeline':{'rows':[]},'footage':[]}]}
    def read_state(self):return copy.deepcopy(self.state)
    def write_state(self,state):self.state=copy.deepcopy(state)
    def get_item(self,state,ident):
        for i in state['items']:
            if i['id']==ident:return i
        raise ValueError('no item')
    def now(self):return 'test'
    def run(self,args,timeout=30):return subprocess.run(args,capture_output=True,check=True,timeout=timeout)
class SoundAssetsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.s=Store(self.tmp.name);self.ident='0123456789abcdef'
    def tearDown(self):self.tmp.cleanup()
    def audio(self,ext,duration=.15):
        p=self.s.DATA/('test'+ext)
        codec={'.wav':'pcm_s16le','.mp3':'libmp3lame','.m4a':'aac','.ogg':'libopus'}[ext]
        self.s.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','sine=frequency=700:sample_rate=22050','-t',str(duration),'-ac','1','-ar','48000','-c:a',codec,str(p)])
        return p.read_bytes()
    @unittest.skipUnless(shutil.which('ffmpeg'),'ffmpeg needed')
    def test_four_formats_normalized_and_deduplicated(self):
        for ext in a.FORMATS:
            blob=self.audio(ext);r=a.attach(self.s,self.ident,blob,'../../selected'+ext);asset=next(x for x in r['sound_assets'] if x['id']==r['uploaded_sound_asset_id'])
            self.assertEqual(asset['name'],'selected'+ext);self.assertEqual(asset['channels'],2);self.assertEqual(asset['sample_rate'],48000);self.assertLessEqual(asset['duration'],10)
            p=a.asset_path(self.s,self.ident,asset);self.assertTrue(p.read_bytes().startswith(b'RIFF'))
            n=len(r['sound_assets']);r2=a.attach(self.s,self.ident,blob,'other'+ext);self.assertEqual(r2['uploaded_sound_asset_id'],asset['id']);self.assertEqual(len(r2['sound_assets']),n)
            self.assertNotIn('uploaded_sound_asset_id',self.s.read_state()['items'][0])
    def test_invalid_size_extension_and_identity(self):
        for blob,name,ident in [(b'', 'x.wav',self.ident),(b'x'*(a.MAX_BYTES+1),'x.wav',self.ident),(b'x','x.m3u8',self.ident),(b'x','x.wav','../bad')]:
            with self.assertRaises(ValueError):a.attach(self.s,ident,blob,name)
        self.assertNotIn('sound_assets',self.s.read_state()['items'][0])
    @unittest.skipUnless(shutil.which('ffmpeg'),'ffmpeg needed')
    def test_overlong_and_corrupt_rejected(self):
        blob=self.audio('.wav',10.2)
        for data in [blob,b'RIFFinvalid']:
            with self.assertRaises(ValueError):a.attach(self.s,self.ident,data,'test.wav')
        self.assertNotIn('sound_assets',self.s.read_state()['items'][0])
    @unittest.skipUnless(shutil.which('ffmpeg'),'ffmpeg needed')
    def test_owned_path_and_symlink_escape_rejected(self):
        r=a.attach(self.s,self.ident,self.audio('.wav'),'s.wav');asset=r['sound_assets'][0]
        with self.assertRaises(ValueError):a.asset_path(self.s,'ffffffffffffffff',asset)
        with self.assertRaises(ValueError):a.asset_path(self.s,self.ident,{**asset,'url':'/media/'+self.ident+'/../../secret'})
        path=a.asset_path(self.s,self.ident,asset);path.unlink();outside=self.s.DATA/'other.wav';outside.write_bytes(b'outside');path.symlink_to(outside)
        with self.assertRaises(ValueError):a.asset_path(self.s,self.ident,asset)
    @unittest.skipUnless(shutil.which('ffmpeg'),'ffmpeg needed')
    def test_failed_state_write_cleans_only_new_upload(self):
        blob=self.audio('.wav')
        with patch.object(self.s,'write_state',side_effect=OSError('disk error')),self.assertRaises(OSError):a.attach(self.s,self.ident,blob,'s.wav')
        self.assertEqual(list((self.s.DATA/'media'/self.ident).glob('sound-*')),[])
        self.assertNotIn('sound_assets',self.s.read_state()['items'][0])
if __name__=='__main__':unittest.main()
