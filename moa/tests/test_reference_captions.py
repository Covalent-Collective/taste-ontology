import unittest,copy
import reference_captions as r

class ReferenceCaptionTests(unittest.TestCase):
    def frame(self,t,text='four',height=.1,color='#FFFFCC'):
        return {'time':t,'width':1920,'height':1080,'texts':[{'text':text,'x':.1,'y':.2,'width':.1,'height':height,'confidence':.9,'color':color}]}
    def test_contained_coordinates_and_grouping(self):
        cues=r.build_tracks([self.frame(0),self.frame(.25),self.frame(.5,'years')],.75)
        self.assertEqual(len(cues),2);self.assertEqual(cues[0]['end'],.5)
        self.assertEqual(cues[0]['caption_style']['position_x'],15)
        self.assertAlmostEqual(cues[0]['caption_style']['position_y'],42.09,places=2)
        self.assertEqual(cues[0]['caption_style']['background_opacity'],0)
    def test_font_growth_and_color_changes_create_cues(self):
        cues=r.build_tracks([self.frame(0),self.frame(.25,height=.2),self.frame(.5,height=.2,color='#000000')],.75)
        self.assertEqual(len(cues),3)
    def test_singleton_and_gaps_preserved(self):
        cues=r.build_tracks([self.frame(0,'i'),dict(self.frame(.25),texts=[]),self.frame(.5,'i')],.6)
        self.assertEqual(len(cues),2);self.assertEqual(cues[-1]['end'],.6)
    def test_simultaneous_different_locations(self):
        frame=self.frame(0);other=copy.deepcopy(frame['texts'][0]);other['x']=.8;frame['texts'].append(other)
        self.assertEqual(len(r.build_tracks([frame],.25)),2)

class ExtractionPersistenceTests(unittest.TestCase):
    def test_extract_preserves_current_timeline_and_script(self):
        import tempfile,json
        from pathlib import Path
        from unittest.mock import patch
        import server as s
        with tempfile.TemporaryDirectory() as folder, patch.object(s,'DATA',Path(folder)):
            item_id='b'*16; source=s.DATA/'media'/item_id/'source.mp4';source.parent.mkdir(parents=True);source.write_bytes(b'synthetic')
            s.write_state({'items':[{'id':item_id,'analysis':{'video':{'duration':.25,'sha256':'stable'}},'reference_captions':{'cues':[{'text':'previous synthetic OCR'}],'source_sha256':'stable'},'script':{'adaptation':'keep'},'timeline':{'rows':[],'source_sha256':'stable'}}],'plans':[]})
            def fake_run(args,timeout):
                if args[0]=='swift':
                    state=s.read_state();state['items'][0]['script']['adaptation']='edited during analysis';s.write_state(state)
                return type('Result',(),{'stdout':b'[]'})()
            with patch.object(s,'run',side_effect=fake_run),patch.object(r.shutil,'which',return_value='/usr/bin/swift'):
                result=r.analyze(s,item_id)
            self.assertEqual(s.read_state()['items'][0]['script']['adaptation'],'edited during analysis')
            self.assertEqual(result['reference_captions']['cues'],[])
            saved=s.read_state()['items'][0]
            self.assertEqual(saved['reference_captions_versions'][0]['cues'][0]['text'],'previous synthetic OCR')
            self.assertEqual(saved['reference_captions']['recognition_strategy'],'vision_ko_en_separate_passes_v1')
    def test_changed_reference_rejects_result(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import server as s
        with tempfile.TemporaryDirectory() as folder, patch.object(s,'DATA',Path(folder)):
            item_id='b'*16; source=s.DATA/'media'/item_id/'source.mp4';source.parent.mkdir(parents=True);source.write_bytes(b'synthetic')
            s.write_state({'items':[{'id':item_id,'analysis':{'video':{'duration':.25,'sha256':'old'}}}],'plans':[]})
            def fake_run(args,timeout):
                if args[0]=='swift':
                    state=s.read_state();state['items'][0]['analysis']['video']['sha256']='changed';s.write_state(state)
                return type('Result',(),{'stdout':b'[]'})()
            with patch.object(s,'run',side_effect=fake_run),patch.object(r.shutil,'which',return_value='/usr/bin/swift'):
                with self.assertRaises(ValueError):r.analyze(s,item_id)
            self.assertNotIn('reference_captions',s.read_state()['items'][0])
