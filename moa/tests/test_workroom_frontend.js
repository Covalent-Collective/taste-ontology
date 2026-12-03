const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(require('node:path').join(__dirname,'../web/app.js'),'utf8'),ctx={structuredClone};vm.createContext(ctx);
vm.runInContext(source.slice(source.indexOf('function referenceItems'),source.indexOf('function render')),ctx);
const items=[{id:'ref',script:{adaptation:'legacy own words'}},{id:'project',project:{kind:'screen_demo'}},{id:'ref2'}];
assert.deepEqual(Array.from(ctx.referenceItems(items),x=>x.id),['ref','ref2']);assert.deepEqual(Array.from(ctx.workroomItems(items),x=>x.id),['project']);assert.deepEqual(Array.from(ctx.legacyWorkItems(items),x=>x.id),['ref']);
vm.runInContext(source.slice(source.indexOf('function alignedSpeech'),source.indexOf('async function scriptEditor')),ctx);
const item={project:{reference:{id:'source',source_sha256:'hash'}}},data={reference_source:{analysis:{video:{sha256:'hash'}},reference_captions:{source_sha256:'hash',cues:[{start:0,end:2,text:'DO NOT COPY',caption_style:{font_family:'serif',font_size:8,position_y:50}},{start:2,end:4,text:'SOURCE',caption_style:{font_family:'sans',font_size:4,position_y:75}}]}}};
const row={start:0,end:4,adaptation:'OWN WORDS',caption_cues:[{start:2.2,end:3.4,text:'OWN CUSTOM',caption_style:{color:'#00FF00'}}],caption_animation:'rise',visual_motion:'slow_zoom',sound_effect:'whoosh'};
const profile=ctx.referenceStyleForTarget(item,data,row,0);assert.equal(profile.style.font_size,4);const before=structuredClone(row);const applied=ctx.importClaraStyle(row,item,0,[],profile);assert(applied);assert.equal(row.caption_cues[0].text,'OWN CUSTOM');assert.equal(row.caption_cues[0].start,2.2);assert.equal(row.caption_cues[0].end,3.4);assert.equal(row.caption_animation,'rise');assert.equal(row.visual_motion,'slow_zoom');assert.equal(row.sound_effect,'whoosh');ctx.undoClaraStyle(applied.undo,[row]);assert.deepEqual(row,before);
data.reference_source.reference_captions.source_sha256='old';assert.equal(ctx.referenceStyleForTarget(item,data,row,0),null);
console.log('Workroom separation/legacy discoverability and general source-style-only mapping preservation passed.');
ctx.esc=x=>String(x??'').replaceAll('&','&amp;').replaceAll('<','&lt;');
vm.runInContext(source.slice(source.indexOf('function referenceEvidence('),source.indexOf('function materialKey(')),ctx);
const evidenceSource={title:'<source>',analysis:{video:{sha256:'fresh'}},transcript:{source_sha256:'fresh',text:'SOURCE ONLY',segments:[{start:0,end:1,text:'SOURCE ONLY'}]},storyboard:{source_sha256:'old',cuts:[{}]},reference_captions:{source_sha256:'fresh',cues:[{}]}};
const evidence=ctx.referenceEvidence(evidenceSource);assert.equal(evidence.storyboard,null);assert.equal(evidence.transcript.text,'SOURCE ONLY');assert.match(ctx.referenceEvidenceMarkup(evidenceSource),/SOURCE ONLY/);assert.match(ctx.referenceEvidenceMarkup(evidenceSource),/&lt;source>/);assert.match(ctx.referenceEvidenceMarkup(evidenceSource),/장면 분석이 아직 없습니다/);
console.log('Reference evidence: stale cuts excluded, current transcript visible separately, source title escaped.');
(async()=>{
 const calls=[],progress=[];const prepared={video:{sha256:'h',audio_present:true},transcript:{source_sha256:'h',segments:[{text:'manual transcript'}]},jobs:{}};
 ctx.api=async()=>structuredClone(prepared);ctx.post=async(path,payload)=>{calls.push([path,payload]);return {...structuredClone(prepared),storyboard:{source_sha256:'h',cuts:[]},jobs:{storyboard:{status:'completed'}}}};
 await ctx.prepareReferenceAnalysis('source','h',()=>true,x=>progress.push(x));assert.equal(calls.length,1);assert.match(calls[0][0],/storyboard$/);assert.equal(calls[0][1].source_sha256,'h');
 calls.length=0;await assert.rejects(()=>ctx.prepareReferenceAnalysis('source','wrong',()=>true,()=>{}),/원본/);assert.equal(calls.length,0);
 await assert.rejects(()=>ctx.prepareReferenceAnalysis('source','h',()=>false,()=>{}),/후속 분석/);assert.equal(calls.length,0);
 const saved={...evidenceSource,timeline:{source_sha256:'fresh',rows:[{},{}]}};assert.doesNotMatch(ctx.referenceEvidenceMarkup(saved),/전체 영상을 한 장면/);
 console.log('Reference preparation: existing transcript preserved, only missing storyboard queued, source/cancellation guards and saved-scene warning verified.');
})().catch(error=>{console.error(error);process.exitCode=1});

assert(!source.includes('compareGrid.prepend(originalScene)'));
assert(source.includes("d.classList.toggle('has-linked-reference',!!data.reference_source)"));
const css=fs.readFileSync(require('node:path').join(__dirname,'../web/style.css'),'utf8');assert(css.includes('.screen-demo-editor.has-linked-reference .focus-original .reference-canvas{display:block!important}'));
console.log('Linked reference disclosure retains its frame/text nodes and overrides reference-free canvas hiding.');

assert(source.includes("$('#scene-watch',d).disabled=!r||!(video||data.reference_source?.video_url)"));
console.log('Linked scene watch enables using the validated source video, without requiring an own-project reference player.');

vm.runInContext(source.slice(source.indexOf('function pauseEditorVideos('),source.indexOf('function referenceEvidence(')),ctx);
const playbackVideo=()=>({paused:false,currentTime:0,pause(){this.paused=true},play(){this.paused=false;return Promise.resolve()},scrollIntoView(){}});
const hiddenStageOne=playbackVideo(),visibleStageThree=playbackVideo(),ownPreview=playbackVideo();
const allPlayers={querySelectorAll:()=>[hiddenStageOne,visibleStageThree,ownPreview]},stageThree={querySelector:selector=>{assert.equal(selector,'.source-evidence video');return visibleStageThree}};
ctx.playLinkedReferenceScene(stageThree,allPlayers,3,5);assert.equal(visibleStageThree.currentTime,3);assert.equal(visibleStageThree.paused,false);assert.equal(hiddenStageOne.paused,true);assert.equal(ownPreview.paused,true);
visibleStageThree.currentTime=5;visibleStageThree.ontimeupdate();assert.equal(visibleStageThree.paused,true);
visibleStageThree.paused=false;ctx.pauseEditorVideos(allPlayers);assert([hiddenStageOne,visibleStageThree,ownPreview].every(v=>v.paused));
assert(source.includes('clearTimeout(photoTimer);pauseEditorVideos(d);referenceEnd=null;'));
console.log('Playback handlers target stage three, stop other players, end at the selected interval, and stop all editor videos.');

const lateStyleData={reference_source:{analysis:{video:{sha256:'h'}},reference_captions:{source_sha256:'h',cues:[{start:1.5,end:4,caption_style:{font_size:5,position_y:70}},{start:5,end:7,caption_style:{font_size:8,position_y:50}}]}}};
const ownScene={id:'own',start:0,end:31.47,adaptation:'KEEP OWN TEXT',caption_style:{font_size:7},caption_animation:'fade'};const ownBefore=structuredClone(ownScene);
assert.equal(ctx.referenceStyleForTarget({},lateStyleData,ownScene,0),null);const lateProfile=ctx.referenceStyleForTarget({},lateStyleData,ownScene,0,[],'cue:0');assert.equal(lateProfile.sample.start,1.5);assert.match(lateProfile.name,/직접 선택한 글자 후보/);
const lateApplied=ctx.importClaraStyle(ownScene,{},0,[],lateProfile);assert.equal(ownScene.adaptation,'KEEP OWN TEXT');assert.equal(ownScene.end,31.47);assert.equal(ownScene.caption_animation,'fade');ctx.undoClaraStyle(lateApplied.undo,[ownScene]);assert.deepEqual(ownScene,ownBefore);
assert.equal(ctx.referenceStyleForTarget({},lateStyleData,{...ownScene,end:1},0),null);
assert.equal(ctx.referenceStyleForTarget({},lateStyleData,{...ownScene,caption_cues:[{start:0,end:1,text:'OWN CUE'}]},0),null);
console.log('Late-onset source style requires an explicitly selected observed caption within a scene, preserves text/times/effects and undo, excludes nonoverlap and unmatched individual cues.');

assert.equal(ctx.referenceStyleForTarget({},lateStyleData,{...ownScene,start:2},0,[],'cue:1').sample.start,5);

const sameStart=structuredClone(lateStyleData);sameStart.reference_source.reference_captions.cues[1].start=1.5;assert.equal(ctx.referenceStyleForTarget({},sameStart,ownScene,0,[],'cue:1').style.font_size,8);

vm.runInContext(source.slice(source.indexOf('function readVoiceoverControls('),source.indexOf('function pauseEditorVideos(')),ctx);
const voiceFields={'#voiceover-select':{value:'owned-audio'},'#voiceover-start':{value:'0.5'},'#voiceover-gain':{value:'0.8'}},voiceRoot={querySelector:q=>voiceFields[q]};
let settings=ctx.readVoiceoverControls(voiceRoot);assert.equal(settings.start,.5);assert.equal(settings.gain,.8);voiceFields['#voiceover-gain'].value='1.2';assert.equal(settings.gain,.8);assert.equal(ctx.readVoiceoverControls(voiceRoot).gain,1.2);voiceFields['#voiceover-select'].value='';assert.equal(ctx.readVoiceoverControls(voiceRoot),null);
assert.equal((source.match(/voiceover:readVoiceoverControls\(d\)/g)||[]).length,2);
console.log('Save and clone read current visible voiceover numbers independently of blur/change events, capturing immutable settings.');
