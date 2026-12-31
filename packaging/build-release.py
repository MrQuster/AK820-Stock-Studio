"""Build a normalized offline Arch binary package and reviewable source archive.
Arch developers may simply use makepkg. This path also works with libarchive
bsdtar and zstd in another Linux distro, without system writes or root.
"""
from pathlib import Path
import argparse, gzip, hashlib, os, shutil, subprocess, sys, tarfile, tempfile

NAME='ak820-stock-studio'; VERSION='0.3.3-1'; ARCH='x86_64'
DEPS=('python','python-gobject','gtk3','python-pillow','ttf-dejavu','polkit')
EPOCH=int(os.environ.get('SOURCE_DATE_EPOCH','1798675200'))
root=Path(__file__).resolve().parents[1]
def digest(p):
    with p.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
def normalize(t):
    t.uid=t.gid=0;t.uname=t.gname='root';t.mtime=EPOCH;t.mode=0o755 if t.isdir() or t.mode & 0o111 else 0o644
    return t
def srcfiles():
    for name in ('README.md','README.ru.md','LICENSE','NOTICE','PKGBUILD','.gitignore'):
        yield root/name
    for directory in ('ak820_stock','packaging','tests','docs','evidence'):
        for p in sorted((root/directory).rglob('*')):
            rel=p.relative_to(root)
            if (not p.is_symlink() and p.is_file() and not any(i.startswith('.') or i=='__pycache__' for i in rel.parts) and
                (p.suffix.lower() in {'.py','.md','.txt','.svg','.desktop','.sh','.png','.service','.json','.gif','.lrc','.css','.toml','.conf','.rules','.tmpl','.jpg','.in','.policy'} or p.name.startswith('LICENSE'))):
                if p.name not in {"igor-protocol.md","deddroid-protocol.md"}: yield p
def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--binary-only',action='store_true');a=p.parse_args()
    out=a.output.resolve();out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out,prefix='.stage-') as raw:
        stage=Path(raw);tree=stage/'tree';tree.mkdir()
        subprocess.run([sys.executable,'-I',root/'packaging/install-tree.py','--source',root,'--root',tree],check=True)
        files=[x for x in tree.rglob('*') if x.is_file()]
        (tree/'.PKGINFO').write_text('\n'.join([f'pkgname = {NAME}',f'pkgbase = {NAME}',f'pkgver = {VERSION}','url = https://github.com/MrQuster/AK820-Stock-Studio','pkgdesc = Native AK820 Pro stock keyboard companion',f'builddate = {EPOCH}','packager = AK820 Studio contributors',f'size = {sum(f.stat().st_size for f in files)}',f'arch = {ARCH}','license = GPL-2.0-or-later','license = MIT',*['depend = '+d for d in DEPS],'optdepend = hyprland: focused window and native theme integration','optdepend = libpulse: optional audio monitor','']))
        for f in tree.rglob('*'): os.utime(f,(EPOCH,EPOCH))
        mt=subprocess.check_output(['bsdtar','-c','--format=mtree','--options','mtree:!all,uid,gid,mode,type,size,link,sha256','--uid','0','--gid','0','--uname','root','--gname','root','-f','-','.PKGINFO','usr'],cwd=tree)
        (tree/'.MTREE').write_bytes(gzip.compress(mt,mtime=0))
        pkg=out/f'{NAME}-{VERSION}-{ARCH}.pkg.tar.zst'
        with tarfile.open(stage/'pkg.tar','w',format=tarfile.GNU_FORMAT) as bundle:
            for name in ('.PKGINFO','.MTREE','usr'): bundle.add(tree/name,arcname=name,filter=normalize)
        subprocess.run(['zstd','-q','-12','-f','-T1',stage/'pkg.tar','-o',pkg],check=True)
        if a.binary_only: print(digest(pkg),pkg.name);return
        installer=out/'install-AK820.sh'
        installer.write_text((root/'packaging/install.in').read_text().replace('@SHA@',digest(pkg)))
        local=out/'install-local.sh'
        local.write_text((root/'packaging/install-local.in').read_text().replace('@SHA@',digest(pkg)))
        local.chmod(0o755)
        installer.chmod(0o755)
        src=out/f'AK820-Stock-Studio-{VERSION}-source.tar.gz'
        with src.open('wb') as f,gzip.GzipFile(filename='',fileobj=f,mode='wb',mtime=0) as gz,tarfile.open(fileobj=gz,mode='w',format=tarfile.GNU_FORMAT) as t:
            for file in srcfiles(): t.add(file,arcname=f'AK820-Stock-Studio-{VERSION}/'+str(file.relative_to(root)),filter=normalize)
        (out/'SHA256SUMS').write_text(''.join(digest(f)+'  '+f.name+'\n' for f in (pkg,src,installer,local)))
        print((out/'SHA256SUMS').read_text(),end='')
if __name__=='__main__': main()
