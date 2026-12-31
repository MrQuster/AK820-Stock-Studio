import io, unittest
from unittest.mock import patch,MagicMock
from ak820_stock import update

def fixture(version='0.3.3'):
    tag='v'+version
    names=[f'ak820-stock-studio-{version}-1-x86_64.pkg.tar.zst','SHA256SUMS']
    return {'tag_name':tag,'html_url':'https://github.com/'+update.REPO+'/releases/tag/'+tag,'draft':False,'prerelease':False,'body':'Stable update','assets':[{'name':n,'size':100,'state':'uploaded','digest':'sha256:'+'a'*64,'browser_download_url':update.RELEASE+tag+'/'+n} for n in names]}

class Updates(unittest.TestCase):
    def test_release(self):
        r=update.parse_release(fixture(),'0.3.2');self.assertEqual(r.version,'0.3.3');self.assertFalse(r.current)
        self.assertEqual(r.notes,'Stable update');self.assertEqual(r.size,100)
    def test_no_rollback(self):
        self.assertTrue(update.parse_release(fixture('0.3.1'),'0.3.2').current)
        self.assertTrue(update.parse_release(fixture('0.3.2'),'0.3.2').current)
        self.assertFalse(update.parse_release(fixture('0.10.0'),'0.9.9').current)
    def test_stable_only(self):
        for key,val in [('draft',True),('prerelease',True),('prerelease',None),('tag_name','v0.3.3-beta'),('tag_name','../../oops'),('html_url','https://evil.example/releases/tag/v0.3.3')]:
            d=fixture();d[key]=val
            with self.subTest(key=key,val=val),self.assertRaises(ValueError):update.parse_release(d,'0.3.2')
    def test_fails_closed_assets(self):
        for idx,key,val in [(0,'digest',None),(1,'digest','sha256:'+'z'*64),(0,'browser_download_url','https://evil.example/pkg'),(0,'size',128*1024**2+1),(1,'size',True),(1,'state','new'),(0,'name','other.pkg')]:
            d=fixture();d['assets'][idx][key]=val
            with self.subTest(idx=idx,key=key),self.assertRaises(ValueError):update.parse_release(d,'0.3.2')
        d=fixture();d['assets'].append(d['assets'][0])
        with self.assertRaises(ValueError):update.parse_release(d,'0.3.2')
    def test_no_shell_arguments(self):
        self.assertEqual(update.command('1.2.3'),['/usr/bin/pkexec','--disable-internal-agent',update.HELPER,'1.2.3'])
        for val in ('--help','v1.2.3','1.2.3;id','01.2.3','1.2.3\n'):
            with self.assertRaises(ValueError):update.command(val)
    def test_install_prints_progress(self):
        child=MagicMock();child.__enter__.return_value=child;child.stdout=io.BytesIO(b'CHECK\nINSTALL\n');child.wait.return_value=0
        with patch.object(update,'install_available',return_value=True),patch.object(update.subprocess,'Popen',return_value=child) as run:
            stages=[];update.install('0.3.3',stages.append)
            self.assertEqual(stages,['CHECK','INSTALL']);self.assertEqual(run.call_args.args[0],update.command('0.3.3'))
    def test_auth_failure(self):
        child=MagicMock();child.__enter__.return_value=child;child.stdout=io.BytesIO(b'auth canceled\n');child.wait.return_value=126
        with patch.object(update,'install_available',return_value=True),patch.object(update.subprocess,'Popen',return_value=child):
            with self.assertRaisesRegex(ValueError,'авторизация'):update.install('0.3.3',lambda _:None)
if __name__=='__main__':unittest.main()

