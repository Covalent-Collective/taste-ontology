import copy,json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
import server
class NarrativeAPI(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
  self.state={'items':[{'id':'a'*16,'analysis':{'video':{'sha256':'source'}},'transcript':{'text':'synthetic'}},{'id':'b'*16,'project':{'reference':{'id':'a'*16,'source_sha256':'source'}},'script':{'adaptation':'KEEP'},'timeline':{'rows':[{'adaptation':'KEEP'}]}}]}
  self.patches=[patch.object(server,'DATA',self.root),patch.object(server,'read_state',side_effect=lambda:copy.deepcopy(self.state)),patch.object(server,'write_state',side_effect=lambda value:self.state.update(copy.deepcopy(value))),patch.object(server.local_generation,'narrative_binding',side_effect=self.binding)]
  for p in self.patches:p.start()
 def tearDown(self):
  for p in reversed(self.patches):p.stop()
  self.tmp.cleanup()
 def binding(self,s,ident):return {'reference_id':'a'*16,'source_sha256':self.state['items'][0]['analysis']['video']['sha256'],'transcript_sha256':self.state['items'][0]['transcript']['text']}
 def result(self,count=2):return dict(self.binding(None,None),status='complete' if count==2 else 'partial',cards=[],coverage={'classified':count,'total':2})
 def wait(self):
  for _ in range(200):
   value=server.narrative_status('b'*16)
   if value['job']['status'] not in ('queued','running'):return value
   time.sleep(.005)
  self.fail('job did not finish')
 def test_only_source_saved_and_partial_retry_retains_better(self):
  project=copy.deepcopy(self.state['items'][1])
  with patch.object(server.local_generation,'analyze_narrative',return_value=self.result()):server.start_narrative('b'*16,{'source_sha256':'source'});self.assertEqual(self.wait()['job']['status'],'complete')
  with patch.object(server.local_generation,'analyze_narrative',return_value=self.result(1)):server.start_narrative('b'*16,{'source_sha256':'source'});value=self.wait()
  self.assertTrue(value['job']['retained_previous']);self.assertEqual(value['analysis']['coverage']['classified'],2);self.assertEqual(project,self.state['items'][1])
 def test_changed_transcript_rejects_commit(self):
  def generate(*args,**kwargs):
   result=self.result();self.state['items'][0]['transcript']['text']='changed';return result
  with patch.object(server.local_generation,'analyze_narrative',side_effect=generate):
   server.start_narrative('a'*16,{'source_sha256':'source'})
   for _ in range(200):
    job=server.NARRATIVE_JOBS[(str(self.root.resolve()),'a'*16)]
    if job['status']=='error':break
    time.sleep(.005)
   self.assertEqual(job['status'],'error');self.assertNotIn('narrative_analysis',self.state['items'][0])
 def test_stale_and_malformed_requests_do_not_write(self):
  before=copy.deepcopy(self.state)
  for value in ([],{'source_sha256':'wrong'}):
   with self.assertRaises(ValueError):server.start_narrative('a'*16,value)
  self.assertEqual(before,self.state)
if __name__=='__main__':unittest.main()
