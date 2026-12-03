import hashlib,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import taste_materials as tm

class TasteTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)/"sample vault";self.root.mkdir()
  self.env=patch.dict(os.environ,{"MOA_TASTE_VAULT":str(self.root)});self.env.start()
  self.reg=patch.object(tm,"registry_path",return_value=Path(self.tmp.name)/"registry.json");self.reg.start()
  self.ident=tm.vaults()["vaults"][0]["id"]
 def tearDown(self):self.reg.stop();self.env.stop();self.tmp.cleanup()
 def note(self,path="03-Insights/기록 노트.md",kind="insight",body="기록으로 하루를 돌아본다",meta="person: 볼트 작성자\nstatus: 미검증"):
  target=self.root/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(f"---\ntype: {kind}\n{meta}\n---\n# {target.stem}\n{body}\n");return target
 def recommend(self,q="기록"):return tm.recommend({"vault_id":self.ident,"query":q})
 def selection(self):
  n=self.recommend()["candidates"][0];return {k:n[k] for k in ("vault_id","path","sha256")}
 def test_provenance_and_story_separation(self):
  self.note();n=self.recommend()["candidates"][0]
  self.assertEqual(n["person"],"볼트 작성자");self.assertEqual(n["status"],"미검증")
  self.assertIn("%20",n["obsidian_url"]);self.assertNotIn("+",n["obsidian_url"])
  snap=tm.snapshot_selections([self.selection()])[0];self.assertNotIn("obsidian_url",snap);self.assertLessEqual(len(snap["excerpt"]),500)
 def test_missing_person_not_search_evidence(self):
  self.note("01-Ontology/unrelated.md","concept","other","")
  self.assertFalse(any("개념·인물" in reason for reason in self.recommend()["candidates"][0]["reasons"]))
 def test_hash_and_forgery(self):
  p=self.note();selection=self.selection()
  with self.assertRaises(ValueError):tm.snapshot_selections([{**selection,"excerpt":"forged"}])
  p.write_text(p.read_text()+"changed")
  with self.assertRaises(ValueError):tm.snapshot_selections([selection])
 def test_path_and_symlink(self):
  p=self.note();vault=tm._vault(self.ident)
  for name in ("../secret.md","03-Insights/../secret.md","03-Insights//x.md","03-Insights/_guide.md"):
   with self.assertRaises(ValueError):tm._read(vault,name)
  (p.parent/"link.md").symlink_to(p)
  with self.assertRaises(ValueError):tm._read(vault,"03-Insights/link.md")
  self.assertEqual(self.recommend()["indexed_notes"],1)
 def test_exclusions_and_limits(self):
  self.note();self.note("99-Prompts/prompt.md");self.note("03-Insights/AGENTS.md");self.note("03-Insights/wrong.md","operator")
  self.assertEqual(self.recommend()["indexed_notes"],1)
  with patch.object(tm,"MAX_NOTE_BYTES",10):self.assertEqual(self.recommend()["indexed_notes"],0)
  with patch.object(tm,"MAX_SCAN_BYTES",10):self.assertTrue(self.recommend()["scan_limited"])
 def test_profile_repellents_never_positive(self):
  self.note(meta="tags: [repellentword]")
  self.note("05-Taste/Taste-Profile.md","taste-profile","## 못 견디는 것 (Repellents)\nrepellentword","owner: Other Author")
  result=self.recommend();self.assertEqual(result["profiles"][0]["owner"],"Other Author")
  self.assertFalse(any("Attractors" in r for r in result["candidates"][0]["reasons"]))
 def test_registry_invalid_and_missing(self):
  path=tm.registry_path()
  for value in ([],{"vaults":[]},{"vaults":{"a":None}}):
   path.write_text(json.dumps(value));self.assertEqual(len(tm.vaults()["vaults"]),1)
  with self.assertRaises(ValueError):tm._vault([])
  with self.assertRaises(ValueError):tm._vault("missing")
 def test_snapshot_change_missing_and_dedup(self):
  p=self.note();sel=self.selection();saved=tm.snapshot_selections([sel,sel]);self.assertEqual(len(saved),1)
  p.write_text(p.read_text()+"change");self.assertTrue(tm.present_saved(saved)[0]["source_changed"])
  p.unlink();self.assertFalse(tm.present_saved(saved)[0]["available"])
 def test_draft_attribution(self):
  self.note("04-Reels/draft.md","reel");self.assertEqual(self.recommend()["candidates"][0]["source_kind"],"existing_draft")
 def test_project_snapshot_clone_and_failed_create(self):
  import copy,server as server,project_versions,editing
  self.note();selection=self.selection()
  with patch.object(server,"DATA",Path(self.tmp.name)/"app-data"):
   server.write_state({"items":[],"plans":[]})
   item=server.create_project({"title":"Own project","duration":2,"material_references":[selection]})
   saved=copy.deepcopy(item["project"]["material_references"])
   editing.save(server,item["id"],"timeline",{"rows":[],"original_story":"MY EXACT STORY"})
   clone=project_versions.clone(server,item["id"],{"title":"Independent version","request_id":"ontology-clone-01","draft":{"script":{"adaptation":"MY EXACT STORY","source_type":"user_provided"}}})
   self.assertEqual(clone["project"]["material_references"],saved)
   self.assertEqual(clone["script"]["adaptation"],"MY EXACT STORY")
   self.assertEqual(editing.editor(server,clone["id"])["material_references"][0]["excerpt"],saved[0]["excerpt"])
   before=server.read_state()
   with self.assertRaises(ValueError):server.create_project({"title":"Stale","material_references":[{**selection,"sha256":"wrong"}]})
   self.assertEqual(server.read_state(),before)
 def test_scan_read_failure_is_not_budget(self):
  self.note()
  with patch.object(tm.os,"scandir",side_effect=PermissionError("denied")):
   result=self.recommend()
  self.assertFalse(result["scan_limited"])
  self.assertGreater(result["scan_diagnostics"]["read_errors"],0)
 def test_cold_scan_timeout_distinguished(self):
  self.note()
  with patch.object(tm.time,"monotonic",side_effect=[0,3]):result=self.recommend()
  self.assertTrue(result["scan_limited"])
  self.assertEqual(result["scan_diagnostics"]["limit_reason"],"time")
 def test_excerpt_prefers_named_source_section(self):
  self.note(body="Long editorial preamble\n## 왜 이게 인사이트인가\n실제 핵심 기록 내용\n## 다른 절\nOther text")
  note=self.recommend()["candidates"][0]
  self.assertEqual(note["excerpt"],"실제 핵심 기록 내용")
  self.assertEqual(note["excerpt_section"],"왜 이게 인사이트인가")
 def test_untyped_draft_and_literal_section_versions(self):
  path=self.root/"04-Reels/EP-test.md";path.parent.mkdir();path.write_text("# Synthetic draft\n## 자막 스크립트\n```\n0:00 [shot] OWN SCRIPT\nnext line\n```\n> editorial instruction\n## 가편집 v3\n```\nNEW VERSION\n```\n")
  notes=tm.drafts({"vault_id":self.ident})["drafts"];self.assertEqual(len(notes),1)
  n=notes[0];result=tm.draft({k:n[k] for k in ("vault_id","path","sha256")})
  self.assertEqual(result["sections"][0]["text"],"0:00 [shot] OWN SCRIPT\nnext line")
  self.assertEqual(result["sections"][1]["text"],"NEW VERSION")
  self.assertTrue(result["sections"][0]["importable"])
  self.assertEqual(tm.snapshot_selections([{k:n[k] for k in ("vault_id","path","sha256")}])[0]["type"],"reel")
 def test_draft_cards_and_missing_blocks(self):
  self.note("04-Reels/cards.md","carousel","## 컷별 원고\n### A\n```\nfirst\n```\n> outside note\n### B\n```\nsecond\n```\n## 캡션\nnot script")
  n=tm.drafts({"vault_id":self.ident})["drafts"][0];r=tm.draft({k:n[k] for k in ("vault_id","path","sha256")})
  self.assertEqual(r["sections"][0]["text"],"first\n\nsecond")
  self.note("04-Reels/cards.md","carousel","## 컷별 원고\nambiguous raw text")
  n=tm.drafts({"vault_id":self.ident})["drafts"][0];r=tm.draft({k:n[k] for k in ("vault_id","path","sha256")})
  self.assertFalse(r["sections"][0]["importable"])
 def test_draft_fenced_heading_and_section_identity(self):
  self.note("04-Reels/test.md","reel","## 자막 스크립트\n```\nfirst\n## literal script heading\nlast\n```\n## 캡션\noutside")
  n=tm.drafts({"vault_id":self.ident})["drafts"][0];identity={k:n[k] for k in ("vault_id","path","sha256")};result=tm.draft(identity)
  self.assertEqual(result["sections"][0]["text"],"first\n## literal script heading\nlast")
  saved=tm.snapshot_selections([{**identity,"section_id":result["sections"][0]["id"]}])[0]
  self.assertEqual(saved["excerpt_section"],"자막 스크립트")
  with self.assertRaises(ValueError):tm.snapshot_selections([{**identity,"section_id":"fake"}])
 def test_insight_literal_prose_and_grouped_sources(self):
  self.note(body="preamble\n## 왜 이게 인사이트인가\n**Literal source claim**\n> attributed quote\n\n[[Other source]]\n## 편집 지시\nNever import this section")
  self.note("04-Reels/draft.md","reel","## 자막 스크립트\n```\nSCRIPT\n```")
  self.note("03-Insights/_dashboard.md","insight","hidden")
  rows=tm.drafts({"vault_id":self.ident})["drafts"];self.assertEqual(len(rows),2)
  note=next(r for r in rows if r["type"]=="insight");identity={k:note[k] for k in ("vault_id","path","sha256")};section=tm.draft(identity)["sections"][0]
  self.assertEqual(section["text"],"**Literal source claim**\n> attributed quote\n\n[[Other source]]")
  self.assertTrue(section["importable"])
  saved=tm.snapshot_selections([{**identity,"section_id":section["id"]}])[0]
  self.assertEqual(saved["type"],"insight");self.assertEqual(saved["status"],"미검증");self.assertEqual(saved["excerpt_section"],"왜 이게 인사이트인가")
  self.assertEqual(saved["sha256"],identity["sha256"])
 def test_directory_entry_budget(self):
  base=self.root/"03-Insights";base.mkdir()
  for i in range(2005):(base/f"x{i}.txt").touch()
  self.assertTrue(self.recommend()["scan_limited"])

if __name__=="__main__":unittest.main()
