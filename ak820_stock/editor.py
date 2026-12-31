"""Portable local drafts. No HID access, macro playback, or shell interpretation."""
import json, os, re, tempfile
from pathlib import Path
from . import stock

ACCENT='#ff9169'
KNOBS=('Громкость','Медиаплеер','Яркость экрана')
USAGES={'A':4, **{chr(65+i):4+i for i in range(26)}, **{str(i):29+i for i in range(1,10)},'0':39,'Enter':40,'Esc':41,'Backspace':42,'Tab':43,'Space':44,'Delete':76,'→':79,'←':80,'↓':81,'↑':82}
MODIFIERS={'Ctrl':1,'Shift':2,'Alt':4,'Super':8}
MAX_PROFILE=128*1024

def config(): return Path(os.environ.get('XDG_CONFIG_HOME',Path.home()/'.config'))/'ak820-studio-stock'/'profiles.json'
def default(i=0):
    return dict(name=f'Профиль {i+1}', app='',accent=ACCENT,colors=dict.fromkeys(stock.KEYS,ACCENT),remaps={},fn_remaps={},macros=[[] for _ in range(4)],knob=KNOBS[0])
def field(value,maxlen):
    if not isinstance(value,str) or len(value)>maxlen or any(ord(x)<32 for x in value): raise ValueError('Некорректный текст в профиле')
    return value
def color(value):
    if not isinstance(value,str) or not re.fullmatch(r'#[0-9A-Fa-f]{6}',value):raise ValueError('Цвет должен иметь вид #RRGGBB')
    return value.lower()
def chord(key,mods,wait):
    if key not in USAGES or not isinstance(mods,list) or len(mods)>4 or any(not isinstance(x,str) or x not in MODIFIERS for x in mods) or type(wait)!=int or not 0<=wait<=5000:raise ValueError('Некорректный шаг макроса')
    return {'key':key,'mods':[x for x in MODIFIERS if x in mods],'wait':wait}
def validated(raw):
    if not isinstance(raw,dict) or not isinstance(raw.get('name'),str): raise ValueError('Это не профиль AK820 Studio')
    d=default();d['name']=field(raw['name'],64).strip() or 'Без названия';d['app']=field(raw.get('app',''),128);d['accent']=color(raw.get('accent',ACCENT));palette=raw.get('colors',{})
    if not isinstance(palette,dict) or not set(palette)<=stock.KEYS.keys():raise ValueError('Неизвестные клавиши в палитре')
    d['colors'].update({k:color(v) for k,v in palette.items()})
    for layer in ('remaps','fn_remaps'):
        rem=raw.get(layer,{})
        if not isinstance(rem,dict) or not set(rem)<=stock.KEYS.keys(): raise ValueError('Неизвестное назначение')
        for k,v in rem.items():
            if not isinstance(v,list) or len(v)!=4 or any(type(x)!=int or not 0<=x<=255 for x in v):raise ValueError('Некорректное назначение')
        stock.remap_table(rem,layer=='fn_remaps'); d[layer]=rem
    steps=raw.get('macros',d['macros'])
    if not isinstance(steps,list) or len(steps)!=4:raise ValueError('В профиле должно быть четыре макроса')
    d['macros']=[]
    for slot in steps:
        # Old versions stored descriptive text, not executable steps; preserve it separately.
        if isinstance(slot,str):d['macros'].append([]);continue
        if not isinstance(slot,list) or len(slot)>24 or any(not isinstance(x,dict) for x in slot):raise ValueError('Некорректный список шагов')
        d['macros'].append([chord(x.get('key'),x.get('mods'),x.get('wait')) for x in slot])
    notes=raw.get('notes',[x if isinstance(x,str) else '' for x in steps]);
    if not isinstance(notes,list) or len(notes)!=4:raise ValueError('Некорректные заметки')
    d['notes']=[field(x,512) for x in notes]; k=raw.get('knob',KNOBS[0]);d['knob']=k if k in KNOBS else KNOBS[0]
    return d

def read_json(path,limit=MAX_PROFILE):
    with Path(path).open('rb') as f:raw=f.read(limit+1)
    if len(raw)>limit:raise ValueError('Слишком большой JSON')
    return json.loads(raw.decode('utf-8-sig'))
def write_json(path,data):
    dest=Path(path); dest.parent.mkdir(parents=True,exist_ok=True);tmp=None
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=dest.parent,delete=False) as f:
            tmp=Path(f.name);json.dump(data,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n');f.flush();os.fsync(f.fileno())
        os.replace(tmp,dest)
    finally:
        if tmp:tmp.unlink(missing_ok=True)
def load():
    try:
        data=read_json(config(),4*MAX_PROFILE); pp=data['profiles'];idx=data.get('active',0)
        if not isinstance(pp,list) or len(pp)!=4:raise ValueError('Ожидалось 4 профиля')
        return [validated(x) for x in pp],idx if type(idx)==int and 0<=idx<4 else 0,''
    except FileNotFoundError:return [default(i) for i in range(4)],0,''
    except (ValueError,OSError,KeyError,TypeError,AttributeError,stock.ProtocolError) as e:return [default(i) for i in range(4)],0,f'Не удалось прочитать профили: {e}. Исходный файл не изменён.'
def save(profiles,active):write_json(config(),{'schema':1,'active':active,'profiles':[validated(x) for x in profiles]})
