import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import server
class PrivateReferenceProfiles(unittest.TestCase):
 def test_optional_private_config_is_source_bound(self):
  with tempfile.TemporaryDirectory() as tmp,patch.object(server,'DATA',Path(tmp)):
   state={'items':[{'id':'synthetic-reference','analysis':{'video':{'sha256':'synthetic-hash'}}}]}
   self.assertEqual(server.local_reference_profiles(state),[])
   config={'profiles':[{'item_id':'synthetic-reference','source_sha256':'synthetic-hash','caption_profiles':[{'start':0,'end':1,'name':'Synthetic','style':{'font_size':5}}]}]}
   path=Path(tmp)/'local-reference-profiles.json';path.write_text(json.dumps(config))
   self.assertEqual(len(server.local_reference_profiles(state)),1)
   state['items'][0]['analysis']['video']['sha256']='replaced';self.assertEqual(server.local_reference_profiles(state),[])
   path.write_text('[');self.assertEqual(server.local_reference_profiles(state),[])
if __name__=='__main__':unittest.main()
