"""Test exact release installer (except distro marker path) against local download fixture."""
import os,sys,tempfile,subprocess
from pathlib import Path
src,pkg=map(lambda s:Path(s).resolve(),sys.argv[1:])
with tempfile.TemporaryDirectory() as base:
    w=Path(base);b=w/'bin';b.mkdir();tmp=w/'tmp';tmp.mkdir();trace=w/'trace';arch=w/'arch';trial=w/'install.sh'
    trial.write_text(src.read_text().replace('/etc/arch-release',str(arch)))
    def stub(n,code):
        p=b/n;p.write_text('#!/bin/sh\nset -eu\n'+code+'\n');p.chmod(0o755)
    stub('uname','echo "$MACHINE"');stub('id','echo "$USERID"')
    stub('curl','''echo curl >> "$TRACE"
dest=''; url=''
while [ "$#" -gt 0 ]; do
 case "$1" in --output) shift; dest="$1";; https://*) url="$1";; esac
 shift
done
[ "$url" = "$URL" ]; [ "$CASE" != network ] || exit 22
cp "$PKG" "$dest"
if [ "$CASE" = tamper ]; then printf x >> "$dest"; fi''')
    stub('pacman','''[ "$1" = -Qp ]; [ "$2" = -- ]; [ -f "$3" ]; echo metadata >> "$TRACE"
if [ "$CASE" = identity ]; then echo 'wrong 0'; else echo 'ak820-stock-studio 0.3.4-1'; fi''')
    stub('sudo','''[ "$1" = pacman ]; [ "$2" = -U ]; [ "$3" = -- ]; [ -f "$4" ]; echo sudo >> "$TRACE"; [ "$CASE" != decline ]''')
    cases=[('ok',True,'x86_64','1000',0,'curl metadata sudo'),('tamper',True,'x86_64','1000',1,'curl'),('identity',True,'x86_64','1000',1,'curl metadata'),('network',True,'x86_64','1000',22,'curl'),('decline',True,'x86_64','1000',1,'curl metadata sudo'),('wrong-os',False,'x86_64','1000',1,''),('wrong-arch',True,'aarch64','1000',1,''),('root',True,'x86_64','0',1,'')]
    for case,linux,machine,uid,code,events in cases:
        if linux:arch.touch()
        else:arch.unlink(missing_ok=True)
        trace.write_text('')
        env=dict(os.environ,PATH=str(b)+':/usr/bin:/bin',TMPDIR=str(tmp),TRACE=str(trace),PKG=str(pkg),URL='https://github.com/MrQuster/AK820-Stock-Studio/releases/download/v0.3.4/'+pkg.name,CASE=case,MACHINE=machine,USERID=uid)
        command=subprocess.run(['/bin/sh',trial],env=env,capture_output=True)
        assert command.returncode==code,(case,command)
        assert trace.read_text().splitlines()==events.split(),case
        assert not list(tmp.iterdir()),case
        print(case,'PASS')
print('8 installer checks, no real network or sudo.')
