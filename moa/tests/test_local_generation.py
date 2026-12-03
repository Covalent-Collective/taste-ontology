import copy,json,threading,unittest
from unittest.mock import patch
import local_generation as g

class Store:
    LOCK=threading.RLock()
    def __init__(self):
        self.ref={'id':'ref','analysis':{'video':{'sha256':'abc'}},'evidence':[{'time':0,'text':'첫 문장은 질문이다.','kind':'observation'}],
          'transcript':{'source_sha256':'abc','segments':[{'start':0,'end':3,'text':'나는 오늘 다시 시작해요'},{'start':3,'end':6,'text':'나의 이야기를 기록해요'}]}}
        self.item={'id':'work','project':{'reference':{'id':'ref','source_sha256':'abc'}},'timeline':{'rows':[{'id':'a','start':0,'end':3},{'id':'b','start':3,'end':6}]}}
        self.state={'items':[self.ref,self.item]}
    def read_state(self):return self.state
    def get_item(self,s,ident):return next(x for x in s['items'] if x['id']==ident)
class LocalGenerationTests(unittest.TestCase):
    def setUp(self):
        self.s=Store();self.payload={'story':'나는 오늘 기록을 시작해요. 내 이야기를 남겨요.'}
        p=patch.object(g,'_flow_roles',return_value=['hook','closing']);p.start();self.addCleanup(p.stop)
    def response(self):return {'rows':[{'id':'a','adaptation':'오늘 기록을 시작해요.'},{'id':'b','adaptation':'내 이야기를 남겨요.'}]}
    def test_readonly_order_and_pacing(self):
        before=copy.deepcopy(self.s.state)
        with patch.object(g,'_generate',return_value=self.response()):
            r=g.draft_story(self.s,'work',self.payload)
        self.assertEqual(before,self.s.state);self.assertTrue(r['local_only']);self.assertTrue(r['requires_review'])
        self.assertEqual([x['id'] for x in r['rows']],['a','b']);self.assertEqual(r['original_story'],self.payload['story'])
        self.assertTrue(all(x['pace_source']=='reference_transcript' for x in r['rows']))
    def test_long_segment_apportioned(self):
        self.s.ref['transcript']['segments']=[{'start':0,'end':6,'text':'가나다라마바사아자차'}]
        with patch.object(g,'_generate',return_value=self.response()):r=g.draft_story(self.s,'work',self.payload)
        self.assertEqual([x['target_units'] for x in r['rows']],[5,5])
    def test_wrong_order_rejected(self):
        result=self.response();result['rows'].reverse()
        with patch.object(g,'_generate',return_value=result),self.assertRaises(ValueError):g.draft_story(self.s,'work',self.payload)
    def test_invented_number_rejected(self):
        result=self.response();result['rows'][0]['adaptation']='나는 30년을 기록해요.'
        with patch.object(g,'_generate',return_value=result),self.assertRaises(ValueError):g.draft_story(self.s,'work',self.payload)
    def test_replaced_reference_rejected(self):
        self.s.ref['analysis']['video']['sha256']='new'
        with self.assertRaises(ValueError):g.draft_story(self.s,'work',self.payload)
    def test_stale_transcript_uses_estimate(self):
        self.s.ref['transcript']['source_sha256']='old'
        with patch.object(g,'_generate',return_value=self.response()):r=g.draft_story(self.s,'work',self.payload)
        self.assertTrue(all(x['pace_source']=='estimated_reading_rate' for x in r['rows']))
    def test_invalid_rows(self):
        for rows in [[],[{'id':'a','start':True,'end':1}],[{'id':'a','start':0,'end':float('nan')}]]:
            with self.assertRaises(ValueError):g.draft_story(self.s,'work',{**self.payload,'rows':rows})
    def test_analysis_requires_evidence_citations(self):
        with patch.object(g,'_generate',return_value={'hypotheses':[{'reason':'주목을 끌 수 있다.','evidence_ids':['fake']}]}),self.assertRaises(ValueError):g.analyze_reference(self.s,'ref')
    def test_analysis_observation_and_inference_distinct(self):
        self.s.ref['evidence'].append({'time':1,'text':'주목을 끌 것 같다.','kind':'inference'})
        with patch.object(g,'_generate',return_value={'hypotheses':[{'reason':'도입 훅: 첫 문장에서 질문을 제시하는 구조입니다. 이어질 답에 대한 궁금증을 유도할 수 있습니다.','evidence_ids':['e1']}]}):r=g.analyze_reference(self.s,'ref')
        self.assertEqual(r['evidence'][1]['evidence_type'],'interpretation');self.assertEqual(r['hypotheses'][0]['kind'],'hypothesis')
    def test_analysis_rejects_labels_and_english_explanations(self):
        for reason in ['도입 훅','The opening asks a question and then gives an answer that could keep the audience interested.']:
            with patch.object(g,'_generate',return_value={'hypotheses':[{'reason':reason,'evidence_ids':['e1']}]}),self.assertRaises(ValueError):
                g.analyze_reference(self.s,'ref')
    def test_analysis_discloses_partial_evidence(self):
        reason='도입 훅: 첫 문장에서 질문을 제시하는 구조입니다. 이어질 답에 대한 궁금증을 유도할 수 있습니다.'
        for note_count,segment_count in [(1,41),(40,39)]:
            self.s.ref['evidence']=[{'time':n,'text':'관찰한 문장입니다.','kind':'observation'} for n in range(note_count)]
            self.s.ref['transcript']['segments']=[{'start':n,'end':n+1,'text':'대본의 한 구간입니다.'} for n in range(segment_count)]
            with patch.object(g,'_generate',return_value={'hypotheses':[{'reason':reason,'evidence_ids':['e1']}]}) as generate:
                r=g.analyze_reference(self.s,'ref')
            self.assertTrue(generate.call_args.args[1]['partial_coverage'])
            self.assertTrue(any('일부만' in text for text in r['limitations']))
    def test_analysis_rejects_empty_result(self):
        with patch.object(g,'_generate',return_value={'hypotheses':[]}),self.assertRaises(ValueError):
            g.analyze_reference(self.s,'ref')
    def test_redirect_refused(self):
        with self.assertRaises(ValueError):g.NoRedirect().redirect_request(None,None,302,'',{},'https://example.com')
    def test_long_context_rejected_without_generation(self):
        with patch.object(g,'status',return_value={'ready':True}),patch.object(g,'_request',return_value={'tokens':[1]*3801}) as request,self.assertRaises(ValueError):g._generate('',{},{} )
        self.assertEqual(request.call_count,1)
        self.assertEqual(request.call_args.args[0],'/tokenize')
    def test_unavailable_not_fake_success(self):
        with patch.object(g,'_request',side_effect=ValueError('off')):
            self.assertFalse(g.status()['ready'])
            with self.assertRaises(ValueError):g._generate('',{},{})



class SemanticFlowTests(unittest.TestCase):
    def setUp(self):
        self.s=Store();self.s.ref['analysis']['video']['duration']=6
        grouping=patch.object(g,'_group_agenda',side_effect=lambda units:units);grouping.start();self.addCleanup(grouping.stop)
        self.blocks={'blocks':[
            {'end_index':0,'role':'hook','summary':'기록을 시작한다는 첫 주장을 제시합니다.','connection':'이어지는 경험을 듣게 하는 도입일 수 있습니다.'},
            {'end_index':1,'role':'closing','summary':'나의 이야기를 남기겠다는 생각으로 끝냅니다.','connection':'앞서 말한 시작의 의미를 결론으로 연결합니다.'}]}
    def flow(self):
        with patch.object(g,'_generate',return_value=self.blocks):
            return g.analyze_reference(self.s,'work',{'mode':'auto'})
    def test_canonical_times_complete_coverage_and_readonly(self):
        before=copy.deepcopy(self.s.state);r=self.flow()
        self.assertEqual([(b['start'],b['end']) for b in r['flow']],[(0,3),(3,6)])
        self.assertEqual([b['segment_ids'] for b in r['flow']],[[0],[1]])
        self.assertEqual(before,self.s.state);self.assertEqual(r['flow_source_sha256'],'abc')
    def test_incomplete_or_repeated_segment_ranges_rejected(self):
        for blocks in [self.blocks['blocks'][:1],[self.blocks['blocks'][0],self.blocks['blocks'][0]]]:
            with patch.object(g,'_generate',return_value={'blocks':blocks}):
                result=g.analyze_reference(self.s,'work',{'mode':'auto'})
            self.assertEqual(result['flow'],[]);self.assertEqual(result['flow_status'],'unavailable')
            self.assertEqual(len(result['agenda_rows']),2)
    def test_token_bound_to_transcript_and_mode(self):
        r=self.flow()
        for payload in [{'mode':'PS','flow_token':r['flow_token']}]:
            with self.assertRaises(ValueError):g._flow_proposal(self.s,self.s.ref,payload)
        self.s.ref['transcript']['segments'][0]['text']='바뀐 전사'
        with self.assertRaises(ValueError):g._flow_proposal(self.s,self.s.ref,{'flow_token':r['flow_token']})
    def test_story_uses_only_own_facts_and_roles(self):
        flow=self.flow();before=copy.deepcopy(self.s.state)
        answer={'rows':[{'id':'agenda-0','adaptation':'나는 커피를 마셨다.','source_fact_ids':['f0']},{'id':'agenda-1','adaptation':'산책을 했다.','source_fact_ids':['f1']}]}
        with patch.object(g,'_generate',return_value=answer) as model:
            r=g.draft_story(self.s,'work',{'story':'나는 커피를 마셨다. / 산책을 했다.','use_reference_flow':True,'flow_token':flow['flow_token']})
        sent=model.call_args.args[1]
        self.assertNotIn('기록',json.dumps(sent,ensure_ascii=False));self.assertNotIn('summary',sent['scenes'][0])
        self.assertEqual(before,self.s.state);self.assertEqual(len(r['rows']),2)
        self.assertTrue(r['requires_review']);self.assertEqual(r['proposal_kind'],'semantic_flow_story')
    def test_missing_own_fact_rejected(self):
        flow=self.flow()
        answer={'rows':[{'id':'agenda-0','adaptation':'커피를 마셨다.','source_fact_ids':['f0']},{'id':'agenda-1','adaptation':'','source_fact_ids':[]}]}
        with patch.object(g,'_generate',return_value=answer),self.assertRaises(ValueError):
            g.draft_story(self.s,'work',{'story':'커피를 마셨다. / 산책을 했다.','use_reference_flow':True,'flow_token':flow['flow_token']})
    def test_canonical_flow_never_silently_truncates(self):
        self.s.ref['transcript']['segments']*=31
        with self.assertRaises(ValueError):self.flow()

    def test_agenda_is_separate_from_large_rhetorical_section(self):
        block={'blocks':[{'end_index':1,'role':'story','summary':'처음부터 끝까지 경험을 이야기하는 구간입니다.','connection':'하나의 경험을 차례로 이어 설명하는 구조입니다.'}]}
        with patch.object(g,'_generate',return_value=block):r=g.analyze_reference(self.s,'work',{})
        self.assertEqual(len(r['flow']),1);self.assertEqual(len(r['agenda_rows']),2)
        self.assertEqual([a['start'] for a in r['agenda_rows']],[0,3])
        self.assertTrue(g.validate_flow(self.s,'work',{'flow_token':r['flow_token']})['valid'])
    def test_sentence_split_uses_exact_word_boundaries_only(self):
        self.s.ref['transcript']['segments']=[{'start':0,'end':6,'text':'나는 걷는다. 나는 기록한다.'}]
        self.s.ref['transcript']['raw']={'segments':[{'words':[
            {'start':0,'end':1,'word':'나는'},{'start':1,'end':2.2,'word':' 걷는다.'},
            {'start':3.4,'end':4,'word':' 나는'},{'start':4,'end':6,'word':' 기록한다.'}]}]}
        speech=g._canonical_speech(self.s.ref);flow=[{'id':'flow-0','role':'story','segment_ids':[0]}]
        rows,warnings=g._agenda_units(self.s.ref,speech,flow)
        self.assertEqual([(r['start'],r['end']) for r in rows],[(0,2.2),(3.4,6)])
        self.s.ref['transcript']['raw']['segments'][0]['words'][0]['word']='다른말'
        rows,_=g._agenda_units(self.s.ref,speech,flow)
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['end'],6)

class AgendaBoundaryTests(unittest.TestCase):
    def units(self,texts):
        return [{'id':'u'+str(i),'start':i*2,'end':(i+1)*2,'text':t,'section_id':'section','role':'story','segment_ids':[i],'evidence_ids':['s'+str(i)]} for i,t in enumerate(texts)]
    def test_korean_continuations_join_without_visual_cut_dependency(self):
        rows=g._group_agenda(self.units(['이유가 뭐냐면','생기가 느껴지거든요','좋아하는 것을 말할 때','눈이 반짝해요','지인이 있었는데','영화를 좋아했어요','취향이 있지만','흐릿해질 때가 많아요']))
        self.assertEqual([r['segment_ids'] for r in rows],[[0],[1],[2,3],[4,5],[6,7]])
        self.assertEqual(rows[2]['agenda'],'좋아하는 것을 말할 때 눈이 반짝해요')
        self.assertTrue(all(r['needs_agenda_review'] for r in rows))
    def test_long_source_never_presented_as_truncated_summary(self):
        row=g._group_agenda(self.units(['긴 문장입니다. '*40]))[0]
        self.assertTrue(row['needs_manual_agenda']);self.assertIn('입력',row['agenda'])
        self.assertGreater(len(row['text']),180)
    def test_invalid_mode_and_separator_only_story(self):
        for mode in [[],{},'unknown']:
            with self.assertRaises(ValueError):g._mode({'mode':mode})
        store=Store()
        with patch.object(g,'_flow_proposal',return_value={'flow':[],'agenda_rows':[]}),self.assertRaises(ValueError):
            g.draft_flow_story(store,'work',{'story':'///'})

    def test_agenda_only_never_calls_model_and_token_is_valid(self):
        store=Store();store.ref['analysis']['video']['duration']=6
        with patch.object(g,'_generate',side_effect=AssertionError('model must not run')) as model:
            r=g.analyze_reference(store,'work',{'agenda_only':True})
        model.assert_not_called()
        self.assertEqual(r['flow_status'],'not_requested');self.assertEqual(r['flow'],[])
        self.assertIsNone(r['flow_error']);self.assertEqual(len(r['agenda_rows']),2)
        self.assertTrue(g.validate_flow(store,'work',{'flow_token':r['flow_token']})['valid'])

    def test_english_asr_boundaries_never_merge_without_punctuation(self):
        units=self.units(['I made a choice to','start showing up online and','I learned a lot'])
        rows=g._group_agenda(units)
        self.assertEqual(len(rows),3)
        self.assertEqual([(r['start'],r['end']) for r in rows],[(0,2),(2,4),(4,6)])
        units[0]['end']=14
        row=g._group_agenda(units[:1])[0]
        self.assertTrue(row['needs_manual_agenda'])

class NarrativeCardTests(unittest.TestCase):
    def setUp(self):
        self.s=Store();self.s.ref['analysis']['video']['duration']=6
    def response(self):
        return {'cards':[{'id':'agenda-'+str(i),'role':role,'source_unclear':False,'title':title,
            'summary':summary,'transition':'앞의 생각을 이번 경험의 설명으로 연결합니다.',
            'question':'내 경험에서 이 생각을 보여 줄 수 있는 일은 무엇인가요?','evidence_ids':['s'+str(i)]}
            for i,role,title,summary in [(0,'hook','기록을 시작하는 선택','오늘 다시 시작하겠다는 생각을 말합니다.'),(1,'closing','내 이야기를 남기기','나의 이야기를 기록하겠다는 말로 마무리합니다.')]]}
    def test_all_agendas_covered_readonly_and_bound(self):
        before=copy.deepcopy(self.s.state);updates=[]
        with patch.object(g,'_generate',return_value=self.response()):
            r=g.analyze_narrative(self.s,'work',progress=updates.append)
        self.assertEqual(before,self.s.state);self.assertEqual(r['status'],'complete')
        self.assertEqual(r['coverage'],{'total':2,'classified':2,'unclassified':0})
        self.assertEqual([(c['start'],c['end']) for c in r['cards']],[(0,3),(3,6)])
        self.assertEqual(r['source_sha256'],'abc');self.assertEqual(len(r['transcript_sha256']),64)
        self.assertEqual(updates[-1]['completed'],2)
    def test_invalid_card_is_explicit_partial_not_fake_success(self):
        response=self.response();response['cards'][1]['evidence_ids']=['s0']
        with patch.object(g,'_generate',return_value=response):r=g.analyze_narrative(self.s,'work')
        self.assertEqual(r['status'],'partial');self.assertEqual(len(r['cards']),2)
        self.assertEqual(r['cards'][1]['status'],'unclassified')
        self.assertEqual(r['cards'][1]['source_excerpt'],'나의 이야기를 기록해요')
    def test_model_failure_preserves_all_source_cards(self):
        with patch.object(g,'_generate',side_effect=ValueError('model unavailable')):r=g.analyze_narrative(self.s,'work')
        self.assertEqual(r['status'],'unavailable');self.assertEqual(len(r['cards']),2)
        self.assertTrue(all(c['role'] is None and c['status']=='unclassified' for c in r['cards']))
    def test_stale_result_rejected_after_model(self):
        def generate(*args,**kwargs):
            self.s.ref['transcript']['segments'][0]['text']='바뀐 문장입니다.'
            return self.response()
        with patch.object(g,'_generate',side_effect=generate),self.assertRaises(ValueError):g.analyze_narrative(self.s,'work')
    def test_unseen_visual_claim_rejected(self):
        response=self.response();response['cards'][0]['transition']='카메라 줌인으로 다음 장면에 관심을 연결합니다.'
        with patch.object(g,'_generate',return_value=response):r=g.analyze_narrative(self.s,'work')
        self.assertEqual(r['cards'][0]['status'],'unclassified')
    def test_deadline_returns_explicit_unclassified_cards(self):
        with patch.object(g,'NARRATIVE_DEADLINE_SECONDS',0),patch.object(g,'_generate') as model:r=g.analyze_narrative(self.s,'work')
        model.assert_not_called();self.assertEqual(r['status'],'unavailable')

    def test_unclear_source_and_forward_transition_are_not_classified(self):
        for change in [{'source_unclear':True},{'transition':'이 이야기는 다음 카드에서 설명할 계획으로 이어집니다.'}]:
            response=self.response();response['cards'][0].update(change)
            with patch.object(g,'_generate',return_value=response):r=g.analyze_narrative(self.s,'work')
            self.assertEqual(r['status'],'partial');self.assertEqual(r['cards'][0]['status'],'unclassified')

    def test_own_story_questions_do_not_copy_reference_or_assume_experience(self):
        response=self.response();response['cards'][0]['question']='그 영화 채널을 운영한 경험은 무엇인가요?'
        with patch.object(g,'_generate',return_value=response):r=g.analyze_narrative(self.s,'work')
        self.assertEqual(r['cards'][0]['question'],g.NARRATIVE_QUESTIONS['hook'])
        self.assertNotIn('영화',r['cards'][0]['question'])
        self.assertEqual(r['cards'][0]['question_method'],'role_prompt_template')

if __name__=='__main__':unittest.main()
