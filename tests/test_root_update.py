"""Offline adversarial checks against the real helper file, no elevated actions."""
import hashlib, importlib.machinery, importlib.util, json, os, sys, unittest
from pathlib import Path
from unittest.mock import patch, Mock
import urllib.request

path=Path(os.environ.get("AK820_TEST_HELPER") or Path(__file__).resolve().parents[1]/"packaging/update_helper.py")
loader=importlib.machinery.SourceFileLoader("priv_update_test",str(path))
spec=importlib.util.spec_from_loader(loader.name,loader)
u=importlib.util.module_from_spec(spec);sys.modules[loader.name]=u;loader.exec_module(u)

V="0.3.3"; INST="0.3.2-1"; PKG=u.package_name(V)
P=b"fake package bytes"; PD=hashlib.sha256(P).hexdigest()
M=(PD+"  "+PKG+"\n").encode(); MD=hashlib.sha256(M).hexdigest()
def raw(**override):
    def a(n,blob,sha):return dict(name=n,size=len(blob),digest="sha256:"+sha,state="uploaded",browser_download_url=u.release_url(V,n))
    release=dict(tag_name="v"+V,draft=False,prerelease=False,html_url=u.GITHUB+"/releases/tag/v"+V,
                 assets=[a(PKG,P,PD),a("SHA256SUMS",M,MD)])
    release.update(override);return release
def encode(o):return json.dumps(o).encode()
class RootUpdater(unittest.TestCase):
    def validate(self,meta=None,target=V,installed=INST):
        return u.validate_release(encode(raw() if meta is None else meta),target,installed)
    def test_happy_metadata_manifest(self):
        pkg,manifest=self.validate();self.assertEqual((pkg.name,pkg.digest,pkg.size),(PKG,PD,len(P)))
        self.assertEqual(manifest.name,"SHA256SUMS")
        u.verify_manifest(M,pkg)
    def test_downgrade_same_or_nonstable(self):
        for v in ('0.3.2','0.3.1','v0.3.4','0.3.4-dev','01.3.4','0.3.1234567','../../tmp/p','--noconfirm','0:0.3.4','0.3.4-1'):
            with self.subTest(v=v),self.assertRaises(u.UpdateError):
                u.stable_newer(v,INST)
    def test_bad_installed_version(self):
        for bad in (None,'0.3.2','2:0.3.2-1','0.3.2-archive','0.3.2-1.2'):
            with self.subTest(bad=bad),self.assertRaises(u.UpdateError):u.stable_newer(V,bad)
    def test_reject_draft_or_wrong_repo(self):
        for overrides in (dict(draft=True),dict(prerelease=True),dict(tag_name="v0.3.4"),dict(html_url="https://evil.example/releases/tag/v"+V),dict(html_url=u.GITHUB+"-fake/releases/tag/v"+V)):
            with self.subTest(overrides=overrides),self.assertRaises(u.UpdateError):self.validate(raw(**overrides))
    def test_wrong_asset_missing_or_duplicate(self):
        for edit in (lambda a:a.pop(),lambda a:a.append(a[0]),lambda a:a[0].update(name=PKG.replace("x86_64","aarch64")),lambda a:a[0].update(state="new")):
            m=raw();edit(m["assets"])
            with self.assertRaises(u.UpdateError):self.validate(m)
    def test_wrong_origin_digest_size(self):
        for changes in ({"browser_download_url":"https://evil.example/package"},{"browser_download_url":u.GITHUB+"2/releases/download/v"+V+"/"+PKG},{"digest":None},{"digest":"sha256:"+"z"*64},{"size":0},{"size":True},{"size":u.PACKAGE_MAX+1}):
            meta=raw();meta["assets"][0].update(changes)
            with self.subTest(changes=changes),self.assertRaises(u.UpdateError):self.validate(meta)
    def test_duplicate_json_keys(self):
        with self.assertRaises(u.UpdateError):u.decode_json(b'{"tag":"v0","tag":"v1"}')
    def test_bad_manifest(self):
        pkg,_=self.validate()
        for data in (b"",b"\xff",M+M,M.replace(PD.encode(),b"a"*64),M.replace(PKG.encode(),b"other.pkg.tar.zst"),M+PD.encode()+b"  ../../evil\n"):
            with self.subTest(data=data),self.assertRaises(u.UpdateError):u.verify_manifest(data,pkg)
    def test_tamper_download_rejected(self):
        pkg,_=self.validate()
        for data in [(P,len(P),MD),(P,len(P)+1,PD),(P,len(P),PD)]:
            with patch.object(u,"fetch",return_value=data):
                if data[1:]==(len(P),PD):self.assertEqual(u.fetch_asset(pkg,1),P)
                else:
                    with self.assertRaises(u.UpdateError):u.fetch_asset(pkg,1)
    def test_status_urls(self):
        for bad in ("http://release-assets.githubusercontent.com/asset","https://evil.example/asset","https://release-assets.githubusercontent.com.evil.com/a","https://evil@release-assets.githubusercontent.com/a","https://release-assets.githubusercontent.com:8443/a","https://release-assets.githubusercontent.com/a#fragment","file:///tmp/a"):
            self.assertFalse(u.allowed_redirect(bad),bad)
        self.assertTrue(u.allowed_redirect("https://release-assets.githubusercontent.com/a?sig=abc"))
        with self.assertRaises(u.UpdateError):u.Redirects(False).redirect_request(None,None,302,"",{}, "https://release-assets.githubusercontent.com/a")
    def test_trust_no_proxy_response_limit(self):
        response=Mock();response.status=200
        response.getheader.side_effect=lambda k,d=None:"3" if k=="Content-Length" else d
        response.read.side_effect=[b"abc",b""]
        opener=Mock();opener.open.return_value.__enter__=Mock(return_value=response);opener.open.return_value.__exit__=Mock()
        with patch.object(u.urllib.request,"build_opener",return_value=opener) as build:
            data,count,digest=u.fetch(u.API,3)
            self.assertEqual((data,count,digest),(b"abc",3,hashlib.sha256(b"abc").hexdigest()))
            self.assertEqual(build.call_args.args[0].proxies,{})
        with patch.object(u.urllib.request,"build_opener",return_value=opener):
            with self.assertRaises(u.UpdateError):u.fetch(u.API,2)
    def test_wrong_arch_pkg_with_exact_name(self):
        with patch.object(u,"pacman_output",side_effect=[u.NAME+" "+V+"-1\n","Name : "+u.NAME+"\nVersion : "+V+"-1\nArchitecture : aarch64\n"]):
            with self.assertRaises(u.UpdateError):u.verify_package(Path("/not-used"),V)
    def test_right_arch_identity(self):
        with patch.object(u,"pacman_output",side_effect=[u.NAME+" "+V+"-1\n","Name : "+u.NAME+"\nVersion : "+V+"-1\nArchitecture : x86_64\n"]):
            u.verify_package(Path("/not-used"),V)
        with patch.object(u,"pacman_output",return_value="other "+V+"-1\n"):
            with self.assertRaises(u.UpdateError):u.verify_package(Path("/not-used"),V)
    def test_no_unprivileged_or_invalid_cli(self):
        with patch.object(u,"update") as update,patch.object(u.os,"getuid",return_value=1000):
            self.assertEqual(u.main([V]),1)
            self.assertEqual(u.main([V,"/tmp/package"]),1)
            self.assertEqual(u.main(["../../evil"]),1)
            update.assert_not_called()
    def test_policy_never_grants_silently(self):
        import xml.etree.ElementTree as E
        policy=Path(os.environ.get("AK820_TEST_POLICY") or Path(__file__).resolve().parents[1]/"packaging/update.policy")
        r=E.parse(policy).getroot()
        self.assertEqual(r.find(".//allow_active").text,"auth_admin")
        self.assertEqual(r.find(".//allow_inactive").text,"no")
        self.assertEqual(r.find(".//allow_any").text,"no")
        self.assertEqual(r.find(".//annotate").text,"/usr/lib/ak820-stock-studio/ak820-update-helper")
if __name__=="__main__":unittest.main()
