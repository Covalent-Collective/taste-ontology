"""Manual story entry snapshots grammar without copying private writing or media."""
import copy, tempfile, unittest
from pathlib import Path
import server as s
import editing as e

class StoryProjectTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.old=s.DATA; s.DATA=Path(self.tmp.name)
        self.ref={'id':'a'*16,'url':'https://www.youtube.com/watch?v=abcdefghijk','title':'Synthetic reference',
                  'analysis':{'video':{'status':'complete','duration':6,'sha256':'verified-source'}},
                  'timeline':{'source_sha256':'verified-source','rows':[
                      {'id':'private-a','start':0,'end':2,'adaptation':'private text',
                       'caption_style':{'font_family':'serif','color':'#FFF2D3'},'footage_id':'private-media',
                       'caption_cues':[{'text':'private cue'}]},
                      {'id':'private-b','start':2,'end':6,'adaptation':'private text 2'}]},
                  'footage':[{'id':'private-media','url':'/private/file.png'}]}
        s.write_state({'items':[self.ref],'plans':[]})
    def tearDown(self):
        s.DATA=self.old; self.tmp.cleanup()
    def create(self,story,**fields):
        return s.create_project({'title':'Separate test','reference_id':self.ref['id'],'story':story,**fields})
    def test_reviewed_hash_and_whole_video_ack_are_atomic(self):
        before=s.read_state()
        with self.assertRaises(ValueError):self.create('Own story',reference_sha256='stale')
        self.assertEqual(s.read_state(),before)
        source=copy.deepcopy(self.ref);source.pop('timeline');s.write_state({'items':[source],'plans':[]});before=s.read_state()
        with self.assertRaises(ValueError):self.create('Own story',reference_sha256='verified-source',accept_whole_reference=False)
        self.assertEqual(s.read_state(),before)
        project=self.create('Own story',reference_sha256='verified-source',accept_whole_reference=True)
        self.assertEqual(project['project']['reference']['timing_basis'],'whole_video')
        self.assertEqual(project['project']['story'],'Own story')
    def test_explicit_agenda_and_short_cues_survive_save_reopen_clone(self):
        import project_versions
        item=self.create('My own first sentence.\n\nMy own second sentence.')
        rows=item['timeline']['rows'];rows[0]['main_agenda']='Source point in one sentence'
        rows[0]['caption_cues']=[{'start':0,'end':1,'text':'My own','caption_style':rows[0]['caption_style']},{'start':1,'end':2,'text':'first sentence.','caption_style':rows[0]['caption_style']}]
        e.save(s,item['id'],'timeline',{'rows':rows})
        reopened=e.editor(s,item['id'])['timeline']['rows'][0]
        self.assertEqual(reopened['main_agenda'],rows[0]['main_agenda']);self.assertEqual([c['text'] for c in reopened['caption_cues']],['My own','first sentence.'])
        clone=project_versions.clone(s,item['id'],{'title':'Agenda version','request_id':'agenda-version-001'})
        self.assertEqual(clone['timeline']['rows'][0]['main_agenda'],rows[0]['main_agenda'])
        self.assertEqual(clone['timeline']['rows'][0]['caption_cues'],reopened['caption_cues'])
    def test_short_caption_regeneration_preserves_manual_cues(self):
        manual={'id':'m','start':0,'end':4,'adaptation':'OWN NEW WORDS','caption_cues':[{'start':1,'end':2,'text':'MANUAL KEEP','caption_style':{}}]}
        result=s.short_caption_proposal([manual],True)['rows'][0]
        self.assertEqual(result['caption_cues'],manual['caption_cues'])
        auto=copy.deepcopy(manual);auto['auto_caption']=True
        result=s.short_caption_proposal([auto],True)['rows'][0]
        self.assertEqual(''.join(c['text'] for c in result['caption_cues']),'OWN NEW WORDS')
        self.assertTrue(result['auto_caption'])
        self.assertEqual(manual['caption_cues'][0]['text'],'MANUAL KEEP')
    def test_new_story_prefers_transcript_agendas_over_physical_cuts_without_ai(self):
        from unittest.mock import patch
        ref=copy.deepcopy(self.ref);ref['analysis']['video']['duration']=16
        ref['timeline']['rows']=[{'id':str(i),'start':i*16/26,'end':(i+1)*16/26} for i in range(26)]
        ref['transcript']={'source_sha256':'verified-source','segments':[{'start':i*2,'end':i*2+1.5,'text':f'Source sentence number {i}.'} for i in range(8)]}
        s.write_state({'items':[ref],'plans':[]});before=copy.deepcopy(ref)
        story='MY OWN STORY remains separately preserved.'
        with patch.object(s.local_generation,'_generate',side_effect=AssertionError('No AI calls allowed')):
            item=self.create(story)
        self.assertEqual(len(item['timeline']['rows']),8)
        self.assertEqual(item['project']['reference']['timing_basis'],'agenda_candidates')
        self.assertEqual(item['project']['story'],story)
        self.assertTrue(all(r.get('main_agenda') for r in item['timeline']['rows']))
        self.assertTrue(all(r.get('auto_caption') is True for r in item['timeline']['rows'] if r['adaptation']))
        self.assertTrue(all(not r['text'] for r in item['timeline']['rows']))
        self.assertEqual(s.read_state()['items'][0],before)
        _,physical,provenance=s.story_reference_plan(s.read_state(),ref['id'],story)
        self.assertEqual(len(physical),26);self.assertEqual(provenance['timing_basis'],'saved_timeline')
    def test_preserves_exact_story_original_and_separates_media(self):
        story='  기록을 모았어요.\n\n나의 화면으로 보여줍니다.  '
        project=self.create(story); rows=project['timeline']['rows']
        self.assertEqual(project['project']['story'],story)
        self.assertEqual(project['script']['adaptation'],story)
        self.assertEqual(project['project']['reference']['allocation'],'paragraphs')
        self.assertEqual([r['adaptation'] for r in rows],['기록을 모았어요.','나의 화면으로 보여줍니다.'])
        self.assertEqual(rows[0]['caption_style']['font_family'],'serif')
        self.assertEqual([(r['start'],r['end']) for r in rows],[(0,2),(2,6)])
        self.assertEqual(project['footage'],[]); self.assertNotIn('video_url',project)
        self.assertTrue(all(r['footage_id'] is None and not r['text'] and r.get('auto_caption') is True for r in rows))
        self.assertTrue(all(''.join(c['text'] for c in r['caption_cues'])==r['adaptation'] for r in rows))
        self.assertEqual(s.read_state()['items'][0],self.ref)
        e.save(s,project['id'],'timeline',{'rows':rows})
        self.assertEqual(s.get_item(s.read_state(),project['id'])['project']['story'],story)
    def test_different_word_counts_never_duplicate_or_drop_words(self):
        for story in ['한글공백없는긴문장입니다','하나 둘 셋 넷 다섯 여섯','one\nline\n\nsecond\n\nthird','hi hi hi']:
            project=self.create(story)
            self.assertEqual(project['project']['reference']['allocation'],'duration_weighted_words')
            self.assertEqual(' '.join(r['adaptation'] for r in project['timeline']['rows']).split(),story.split())
    def test_stale_timeline_uses_valid_cuts_and_whole_video_fallback(self):
        ref=copy.deepcopy(self.ref); ref['timeline']['source_sha256']='old'
        ref['storyboard']={'source_sha256':'verified-source','cuts':[{'start':0,'end':3},{'start':3,'end':6}]}
        s.write_state({'items':[ref],'plans':[]})
        project=self.create('one two')
        self.assertEqual(project['project']['reference']['timing_basis'],'cut_candidates')
        self.assertEqual(project['timeline']['rows'][0]['end'],3)
        ref['storyboard']['source_sha256']='old'; s.write_state({'items':[ref],'plans':[]})
        project=self.create('one two')
        self.assertEqual(project['project']['reference']['timing_basis'],'whole_video')
        self.assertEqual(len(project['timeline']['rows']),1)
    def test_invalid_requests_are_atomic_and_projects_cannot_be_references(self):
        for fields in ({'story':''},{'story':'x'*8001},{'reference_id':'missing'}, {'reference_id':None}):
            before=s.read_state()
            payload={'title':'Bad','reference_id':self.ref['id'],'story':'text',**fields}
            with self.assertRaises(ValueError):s.create_project(payload)
            self.assertEqual(s.read_state(),before)
        p=self.create('synthetic')
        with self.assertRaises(ValueError):self.create('synthetic',reference_id=p['id'])
        ref=copy.deepcopy(self.ref);ref['analysis']['video']['duration']=121
        s.write_state({'items':[ref],'plans':[]})
        with self.assertRaises(ValueError):self.create('synthetic')

if __name__=='__main__': unittest.main()
