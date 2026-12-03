"""Portable fonts and release boundaries; uses synthetic temporary files only."""
import hashlib,json,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import portable_runtime as p
from scripts import prepare_release as release

class PortableTests(unittest.TestCase):
    def test_bundled_language_mapping(self):
        with patch.dict(os.environ,{'MOA_FONT_MODE':'portable'}):
            self.assertTrue(p.portable_fonts())
        for family,text,name in [('didot','My day','BodoniModa.ttf'),('didot','내 하루','NotoSerifKR.ttf'),('serif','Hello','NotoSerifKR.ttf'),('sans','나의 하루','NotoSansKR.ttf'),('mono','123','NotoSansMono.ttf')]:
            self.assertEqual(Path(p.bundled_font(family,text)).name,name)
            self.assertTrue(Path(p.bundled_font(family,text)).is_file())
    def test_bundled_fonts_match_pinned_upstream_manifest(self):
        folder=p.ROOT/'assets/fonts'
        sources=json.loads((folder/'SOURCES.json').read_text())
        self.assertEqual(sources['license'],'SIL Open Font License 1.1')
        for item in sources['files']:
            data=(folder/item['path']).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(),item['sha256'])
        self.assertEqual(len(list(folder.glob('*-OFL.txt'))),4)
    def test_missing_explicit_interpreter_has_clear_error(self):
        with patch.dict(os.environ,{'MOA_RENDER_PYTHON':'/nonexistent/synthetic/python'}):
            with self.assertRaisesRegex(ValueError,'Pillow'):p.renderer_python()
    def test_release_does_not_copy_private_state(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)/'source';root.mkdir();(root/'safe.py').write_text('print("synthetic")')
            (root/'data').mkdir();(root/'data/private.txt').write_text('private fixture')
            (root/'.git').mkdir();(root/'models').mkdir()
            (root/'private-vault').mkdir();(root/'private-vault/notes.md').write_text('SYNTHETIC PRIVATE NOTE EXCLUDED')
            (root/'data/local-settings.json').write_text('{"vault":"/synthetic/private-vault"}')
            out=Path(folder)/'candidate'
            with patch.object(release,'ROOT',root),patch.object(release,'FILES',['safe.py']),patch.object(release,'OPTIONAL',[]),patch.object(release,'FONT_FILES',[]):
                result=release.build(out)
            self.assertEqual({p.name for p in out.iterdir()},{'safe.py','RELEASE_MANIFEST.json'})
            self.assertFalse(result['git_history_in_candidate']);self.assertFalse(result['published'])
            with self.assertRaises(ValueError):release.build(out)
if __name__=='__main__':unittest.main()
