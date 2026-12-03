import io,tempfile,threading,unittest,urllib.request,urllib.error,wave
from pathlib import Path
from unittest.mock import patch
import server as s

class VoiceoverHTTPTests(unittest.TestCase):
 def test_voiceover_get_and_range_and_path_boundaries(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);blob=io.BytesIO()
   with wave.open(blob,'wb') as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(8000);w.writeframes(b'\x00\x00'*80)
   raw=blob.getvalue();relative='a'*16+'/voiceover-'+'b'*16+'/source.wav';path=root/'media'/relative;path.parent.mkdir(parents=True);path.write_bytes(raw)
   with patch.object(s,'DATA',root):
    http=s.ThreadingHTTPServer(('127.0.0.1',0),s.Handler);thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start();base=f'http://127.0.0.1:{http.server_port}/media/'
    try:
     with urllib.request.urlopen(base+relative) as result:
      self.assertEqual(result.status,200);self.assertIn('audio/',result.headers['Content-Type']);self.assertEqual(result.headers['Accept-Ranges'],'bytes');self.assertEqual(result.read(),raw)
     with urllib.request.urlopen(urllib.request.Request(base+relative,headers={'Range':'bytes=12-31'})) as result:
      self.assertEqual(result.status,206);self.assertEqual(result.headers['Content-Range'],f'bytes 12-31/{len(raw)}');self.assertEqual(result.read(),raw[12:32])
     with self.assertRaises(urllib.error.HTTPError) as invalid:urllib.request.urlopen(urllib.request.Request(base+relative,headers={'Range':'bytes=9999-'}))
     self.assertEqual(invalid.exception.code,416)
     for bad in (relative.replace('voiceover-','arbitrary-'),relative.replace('source.wav','private.wav'),'../private.wav'):
      with self.assertRaises(urllib.error.HTTPError) as rejected:urllib.request.urlopen(base+bad)
      self.assertEqual(rejected.exception.code,404)
     path.unlink();outside=root/'outside.wav';outside.write_bytes(raw);path.symlink_to(outside)
     with self.assertRaises(urllib.error.HTTPError) as rejected:urllib.request.urlopen(base+relative)
     self.assertEqual(rejected.exception.code,404)
    finally:http.shutdown();http.server_close();thread.join(timeout=2)
if __name__=='__main__':unittest.main()
