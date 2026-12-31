import json, os, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from ak820_stock import editor,stock
from ak820_stock.layout import LAYOUT

class NativeEditor(unittest.TestCase):
    def test_layout_exact(self):
        self.assertEqual(len(LAYOUT),82);self.assertEqual([n for n,*_ in LAYOUT if n!='dial'],list(stock.KEYS))
        self.assertEqual(next(r for r in LAYOUT if r[0]=='space')[4],25);self.assertEqual(next(r for r in LAYOUT if r[0]=='up')[3],18)
    def test_profile_roundtrip(self):
        with tempfile.TemporaryDirectory() as td,patch.dict(os.environ,XDG_CONFIG_HOME=td):
            pp,idx,err=editor.load();self.assertEqual(idx,0);self.assertFalse(err)
            pp[1]['macros'][1]=[editor.chord('A',['Alt','Ctrl'],25)];pp[1]['app']='kitty';pp[1]['colors']['esc']='#00ee11'
            editor.save(pp,1);loaded,i,err=editor.load();self.assertEqual((err,i),('',1));self.assertEqual(loaded[1]['macros'][1][0]['mods'],['Ctrl','Alt']);self.assertEqual(loaded[1]['colors']['esc'],'#00ee11')
            self.assertEqual(editor.config().stat().st_mode & 0o777,0o600)
    def test_bad_profile_not_overwritten(self):
        with tempfile.TemporaryDirectory() as td,patch.dict(os.environ,XDG_CONFIG_HOME=td):
            path=editor.config();path.parent.mkdir(parents=True);path.write_text('corrupt');self.assertTrue(editor.load()[2]);self.assertEqual(path.read_text(),'corrupt')
    def test_reject_unknown_and_protected(self):
        for p in ({'colors':{'bogus':'#000000'}},{'remaps':{'fn':[2,0,4,0]}},{'fn_remaps':{'esc':[2,0,4,0]}},{'colors':{'esc':'rgb(1,2,3)'}},{'macros':[[{'key':'shell','mods':[],'wait':1}],[],[],[]]}):
            with self.subTest(p=p):
                with self.assertRaises((ValueError,stock.ProtocolError)):editor.validated(dict(name='T',**p))
    def test_old_notes_preserved_without_execution(self):
        p=editor.validated(dict(name='Legacy',macros=['Ctrl+C','test','','']))
        self.assertEqual(p['notes'][:2],['Ctrl+C','test']);self.assertEqual(p['macros'],[[],[],[],[]])
    def test_size_bound(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'profile.json';p.write_bytes(b' '*513)
            with self.assertRaises(ValueError):editor.read_json(p,512)
    def test_reject_malformed_step(self):
        for key,mods,delay in [('A',['Bad'],0),('A',[],True),('A',[],5001),('A','Ctrl',1)]:
            with self.assertRaises(ValueError):editor.chord(key,mods,delay)
if __name__=='__main__':unittest.main()
