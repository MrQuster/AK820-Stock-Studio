"""Unprivileged update metadata viewer and fixed polkit invocation.

No downloaded files become trusted inputs. The separately installed helper
re-fetches and verifies the exact authenticated release in a root-owned location.
"""
from dataclasses import dataclass
import json,os,re,subprocess,urllib.request
from pathlib import Path

REPO='MrQuster/AK820-Stock-Studio'
API='https://api.github.com/repos/'+REPO+'/releases/latest'
RELEASE='https://github.com/'+REPO+'/releases/download/'
HELPER='/usr/lib/ak820-stock-studio/ak820-update-helper'
PKEXEC='/usr/bin/pkexec'
LAUNCHER='/usr/bin/ak820-stock-studio'
MAX_RESPONSE=1024*1024
VERSION=re.compile(r'(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})\Z')
DIGEST=re.compile(r'sha256:[0-9a-f]{64}\Z')

@dataclass(frozen=True)
class Release:
    version:str
    notes:str
    size:int
    current:bool=False

def tuple_version(v):
    if not isinstance(v,str) or not VERSION.fullmatch(v):raise ValueError('Неизвестный формат версии.')
    return tuple(map(int,v.split('.')))

def parse_release(data,installed):
    installed_tuple=tuple_version(installed)
    if not isinstance(data,dict) or data.get('draft') is not False or data.get('prerelease') is not False:raise ValueError('Релиз не является стабильным.')
    tag=data.get('tag_name')
    if not isinstance(tag,str) or not tag.startswith('v'):raise ValueError('Некорректный тег релиза.')
    v=tag[1:];target=tuple_version(v)
    if data.get('html_url')!='https://github.com/'+REPO+'/releases/tag/'+tag:raise ValueError('Релиз не принадлежит ожидаемому репозиторию.')
    if target<=installed_tuple:return Release(v,'',0,True)
    name=f'ak820-stock-studio-{v}-1-x86_64.pkg.tar.zst'
    assets=data.get('assets')
    if not isinstance(assets,list) or len(assets)>200:raise ValueError('Не найдены файлы стабильного релиза.')
    def asset(expected,max_size):
        found=[a for a in assets if isinstance(a,dict) and a.get('name')==expected]
        if len(found)!=1:raise ValueError('Отсутствует единственный проверяемый файл: '+expected)
        a=found[0];size=a.get('size');digest=a.get('digest')
        if type(size)!=int or not 0<size<=max_size or a.get('state')!='uploaded' or a.get('browser_download_url')!=RELEASE+tag+'/'+expected or not isinstance(digest,str) or not DIGEST.fullmatch(digest):raise ValueError('GitHub не подтвердил данные файла: '+expected)
        return size
    size=asset(name,64*1024*1024);asset('SHA256SUMS',65536)
    raw=data.get('body') or ''
    # Release notes are plain text, not markup or a web view.
    notes=''.join(c if c.isprintable() or c in '\n\t' else ' ' for c in raw[:2200]) if isinstance(raw,str) else ''
    return Release(v,notes.strip(),size,False)

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def request_metadata(installed):
    request=urllib.request.Request(API,headers={'Accept':'application/vnd.github+json','User-Agent':'AK820-Stock-Studio/'+installed,'X-GitHub-Api-Version':'2022-11-28'})
    opener=urllib.request.build_opener(NoRedirect())
    with opener.open(request,timeout=8) as response:
        if response.geturl()!=API or response.status!=200:raise ValueError('Неожиданный адрес ответа GitHub.')
        raw=response.read(MAX_RESPONSE+1)
    if len(raw)>MAX_RESPONSE:raise ValueError('Слишком большой ответ GitHub.')
    return parse_release(json.loads(raw),installed)

def install_available():
    return os.path.isfile(HELPER) and os.access(HELPER,os.X_OK) and os.path.isfile(PKEXEC) and os.access(PKEXEC,os.X_OK)

def command(version):
    tuple_version(version)
    return [PKEXEC,'--disable-internal-agent',HELPER,version]

def install(version,progress):
    """A single explicit call. Only version crosses the privilege boundary."""
    if not install_available():raise ValueError('Нужна пакетная установка AK820 Studio и работающий агент polkit.')
    with subprocess.Popen(command(version),stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,close_fds=True) as child:
        # Fixed helper emits plain stage messages; ignore oversized or invalid data.
        while True:
            raw=child.stdout.readline(4097)
            if not raw:break
            line=''.join(c for c in raw.decode('utf-8','replace').strip() if c.isprintable())[:360]
            if line:progress(line)
        result=child.wait()
    if result==0:return
    if result in (126,127):raise ValueError('Системная авторизация отменена или недоступна. Обновление не завершено.')
    raise ValueError('Установка не завершена (код '+str(result)+'). Проверьте сообщение выше и повторите позже.')

