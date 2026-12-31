#!/usr/bin/env python3
"""AK820 Studio · local 128×128 music preview. No networking, audio, USB or firmware access."""
from __future__ import annotations
import argparse
from bisect import bisect_right
import functools
import io
import math
import os
from pathlib import Path
import re
import stat
import tempfile
import time
import unicodedata
from urllib.parse import unquote, urlsplit
from PIL import Image, ImageDraw, ImageFont, ImageOps

SIZE = 128
S = 2
ACCENT = "#79e5d1"
MAX_LRC = 256 * 1024
MAX_ART = 8 * 1024 * 1024
# Wholly synthetic examples: no real artist or copyrighted lyrics required.
DEMO = dict(status="Playing", title="Night Geometry", artist="Studio Session", duration=198, position=41.8)
DEMO_LRC = ((0., "A quiet skyline"), (39., "Soft lights in orbit"), (43., "The room turns blue"), (46., "A quiet skyline"))
_TAG = re.compile(r"\[(\d{1,4}):([0-5]\d)(?:[.:](\d{1,3}))?\]")
_OFFSET = re.compile(r"\[offset:\s*([+-]?\d{1,8})\s*\]", re.I)

def clean(value, limit=180):
    if not isinstance(value, str):
        return ""
    return " ".join("".join(c if (c.isprintable() and unicodedata.category(c) != "Cf") else " " for c in value[:max(limit * 2, 256)]).split())[:limit]

def num(value, default=0., low=0., high=1e8):
    try:
        v = float(value)
        return min(high, max(low, v)) if math.isfinite(v) else default
    except (ValueError, TypeError, OverflowError):
        return default

def parse_lrc(text):
    """Local timed text. Positive [offset] means display lines that many ms earlier."""
    if not isinstance(text, str) or len(text.encode('utf-8',errors='replace')) > MAX_LRC:
        raise ValueError("LRC is not text or exceeds 256 KiB")
    offset = 0
    offsets = _OFFSET.findall(text)
    if offsets:
        offset = int(offsets[-1]) / 1000
    entries = {}
    for line in text.lstrip("\ufeff").splitlines():
        matches = list(_TAG.finditer(line))
        if not matches:
            continue
        caption = clean(line[matches[-1].end():], 300)
        for m in matches:
            minute, second, fraction = m.groups()
            t = int(minute)*60 + int(second) + (int(fraction)/10**len(fraction) if fraction else 0) - offset
            entries[max(0., t)] = caption  # an empty timestamp clears the previous line
            if len(entries) > 8192:
                raise ValueError("LRC contains too many timestamps")
    return tuple(sorted(entries.items()))

def current_line(lines, position):
    if not lines:
        return ""
    i = bisect_right(lines, num(position), key=lambda row: row[0]) - 1
    return clean(lines[i][1], 300) if i >= 0 else ""

def read_regular(path, limit):
    """Read a bounded, non-special local file without blocking on a FIFO."""
    if not stat.S_ISREG(os.stat(path).st_mode):
        raise ValueError('Expected a regular local file')
    fd = os.open(path, os.O_RDONLY | getattr(os,'O_NONBLOCK',0) | getattr(os,'O_CLOEXEC',0))
    with os.fdopen(fd,'rb') as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_size <= 0 or st.st_size > limit:
            raise ValueError("Expected a regular file within the size limit")
        data = f.read(limit + 1)
        if len(data) > limit:
            raise ValueError("File too large")
        return data

def load_lrc(path):
    if Path(path).suffix.lower() != ".lrc":
        raise ValueError("Select a local .lrc file")
    return parse_lrc(read_regular(path, MAX_LRC).decode('utf-8-sig'))

def art_path(value):
    if not isinstance(value,str) or len(value)>4096:
        return None
    try:
        u = urlsplit(value)
        if u.scheme and (u.scheme != 'file' or u.netloc not in ('','localhost') or u.query or u.fragment):
            return None
        value = unquote(u.path) if u.scheme else value
        p = Path(value)
        if not p.is_absolute() or '\0' in value:
            return None
        if p.parts[1:2] in (('dev',),('proc',),('sys',)) or '..' in p.parts:
            return None
        p = p.resolve(strict=True)
        if p.parts[1:2] in (('dev',),('proc',),('sys',)):
            return None
        return p
    except (OSError,ValueError,RuntimeError):
        return None

@functools.lru_cache(maxsize=8)
def _cover(path, mtime, size):
    try:
        with Image.open(io.BytesIO(read_regular(path,MAX_ART)), formats=('JPEG','PNG','WEBP','GIF')) as src:
            if src.width * src.height > 12_000_000 or max(src.size)>8192:
                return None
            src.draft("RGB", (256,256))
            img = ImageOps.exif_transpose(src)
            img.thumbnail((256,256),Image.Resampling.LANCZOS)
            return img.convert("RGB")
    except (OSError,ValueError,SyntaxError,Image.DecompressionBombError):
        return None

def read_cover(value):
    p = art_path(value)
    if p is None:
        return None
    try:
        st = p.stat()
        if not stat.S_ISREG(st.st_mode) or not 0 < st.st_size <= MAX_ART:
            return None
        return _cover(str(p), st.st_mtime_ns, st.st_size)
    except (OSError, ValueError):
        return None

def idle_snapshot():
    return {"status":"Stopped","title":"","artist":"","position":0.,"duration":0.}

def read_player():
    """Read-only session MPRIS. Bounded sync operation: call on a worker, not the GTK tick."""
    try:
        from gi.repository import Gio, GLib
    except ImportError:
        return idle_snapshot()
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION,None)
        def call(dest,path,interface,method,args,ms):
            return bus.call_sync(dest,path,interface,method,args,None,Gio.DBusCallFlags.NO_AUTO_START,ms,None).unpack()[0]
        names = call('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus','ListNames',None,400)
        paused = None
        deadline = time.monotonic() + 1.5
        for name in sorted(n for n in names if n.startswith('org.mpris.MediaPlayer2.'))[:16]:
            if time.monotonic() >= deadline:
                break
            try:
                d = call(name,'/org/mpris/MediaPlayer2','org.freedesktop.DBus.Properties','GetAll',
                         GLib.Variant('(s)',('org.mpris.MediaPlayer2.Player',)),220)
            except GLib.Error:
                continue
            status = d.get('PlaybackStatus')
            if status not in ('Playing','Paused'):
                continue
            m = d.get('Metadata') or {}
            artists = m.get('xesam:artist',())
            item = dict(status=status,title=clean(m.get('xesam:title')),artist=clean(", ".join(clean(a,64) for a in artists[:6])) if isinstance(artists,(list,tuple)) else clean(artists),art_url=clean(m.get('mpris:artUrl'),4000),position=num(d.get('Position'),0,0,1e15)/1e6,duration=num(m.get('mpris:length'),0,0,1e15)/1e6,track_id=clean(m.get('mpris:trackid')),rate=num(d.get('Rate'),1,0,16))
            if status == 'Playing':
                return item
            if paused is None:
                paused = item
        return paused or idle_snapshot()
    except (GLib.Error,TypeError,ValueError,AttributeError,RuntimeError):
        return idle_snapshot()

@functools.lru_cache(maxsize=24)
def font(n,bold=False):
    name = 'DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf'
    try:
        return ImageFont.truetype(name,n*S)
    except OSError:
        return ImageFont.load_default(size=n*S)

def color(v):
    if not isinstance(v,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',v):
        v=ACCENT
    return tuple(int(v[i:i+2],16) for i in (1,3,5))

def mix(a,b,f):
    return tuple(round(x+(y-x)*f) for x,y in zip(a,b))

INK=(236,245,246); MUTED=(163,185,186); BG=(9,15,21)

class Canvas:
    def __init__(self):
        self.im=Image.new("RGB",(SIZE*S,SIZE*S),BG)
        self.d=ImageDraw.Draw(self.im)
    def box(self,x,y,w,h,col):
        if w>0 and h>0:
            self.d.rectangle((round(x*S),round(y*S),round((x+w)*S)-1,round((y+h)*S)-1),fill=col)
    def line(self,pts,col,width=1):
        self.d.line([(round(x*S),round(y*S)) for x,y in pts],fill=col,width=max(1,round(width*S)),joint="curve")
    def text(self,x,y,txt,n,col=INK,bold=False):
        self.d.text((round(x*S),round(y*S)),txt,font=font(n,bold),fill=col,anchor='lt',stroke_width=0)
    def width(self,s,n,bold=False):
        return self.d.textlength(s,font=font(n,bold))/S
    def out(self):
        return self.im.resize((SIZE,SIZE),Image.Resampling.LANCZOS)

def ellipsis(c,s,width,n,bold=False):
    if c.width(s,n,bold)<=width:
        return s
    lo,hi=0,len(s)
    while lo<hi:
        mid=(lo+hi+1)//2
        if c.width(s[:mid]+'…',n,bold)<=width: lo=mid
        else: hi=mid-1
    return s[:lo].rstrip()+'…'

def twolines(c,s,width,n):
    words=s.split()
    first=''
    while words and c.width((first+' '+words[0]).strip(),n,True)<=width:
        first=(first+' '+words.pop(0)).strip()
    if not first and words:
        first=ellipsis(c,words.pop(0),width,n,True)
    return first,ellipsis(c,' '.join(words),width,n,True)

def clocklabel(t):
    t=int(num(t,0,0,359999))
    return f'{t//60}:{t%60:02d}'

def header(c,label,stamp,accent):
    c.box(5,6,2,7,accent); c.text(10,6,label,7,INK,True)
    c.text(123-c.width(stamp,7),6,stamp,7,MUTED)

def title(c,string,y,width,size,t,animate=True):
    if c.width(string,size,True)>width and c.width(string,size-1,True)<=width: size-=1
    if c.width(string,size,True)<=width or not animate:
        c.text(5,y,ellipsis(c,string,width,size,True),size,INK,True); return
    # The scroll starts and ends at rest; the full string is not used as a giant bitmap.
    span=c.width(string,size,True)-width
    move=span/19.0
    phase=t%(move*2+3.0)
    if phase < 1.5: x=0.
    elif phase < 1.5+move: x=(phase-1.5)/move
    elif phase < 3.0+move: x=1.
    else: x=1.-(phase-3.0-move)/move
    x=min(1.,max(0.,x)); x=x*x*(3.-2.*x)
    layer=Image.new('RGB',(round(width*S),round((size+4)*S)),BG)
    ImageDraw.Draw(layer).text((round(-span*x*S),0),string,font=font(size,True),fill=INK,anchor='lt')
    c.im.paste(layer,(5*S,round(y*S)))

def hero(c,y,h,accent,t,art,bins,visual):
    x0,w=5,118
    dark=mix(BG,accent,.10); bottom=mix(BG,accent,.20)
    for a in range(h):
        c.box(x0,y+a,w,1,mix(dark,bottom,a/h))
    start=x0
    if art is not None:
        cropped=ImageOps.fit(art,(h*S,h*S),method=Image.Resampling.LANCZOS)
        c.im.paste(cropped,(x0*S,y*S)); start=x0+h+2
    # Layered contours evoke a topographic vinyl groove. Without input levels,
    # this is deliberately an ambient motion graphic, not a measured spectrum.
    area=x0+w-start
    if not visual:
        for k in range(3):
            c.line([(start+area*.18,y+h*.77-k*3),(start+area*.54,y+h*.33-k*3),(start+area*.85,y+h*.66-k*3)],mix(dark,accent,.17+.10*k),.6)
        return
    valid=[num(v,0,0,1) for v in bins[:64]] if isinstance(bins,(list,tuple)) and bins else []
    for k in range(9):
        pts=[]
        for px in range(int(area)):
            u=px/max(1.,area-1)
            shoulder=math.sin(math.pi*u)**.7
            a=math.sin(u*5.9 + t*.85 + k*.20)*.5+.5
            b=(math.sin(u*11.2-t*.52+k*.17)*.5+.5)
            if valid:
                q=u*(len(valid)-1); i=int(q)
                a=valid[i]+(valid[min(i+1,len(valid)-1)]-valid[i])*(q-i)
            level=(.17 + .51*a + .15*b)*shoulder
            v=.92-(.13+k*.064)*level - .022*k
            pts.append((start+px,y+max(1.,min(h-2,v*h))))
        c.line(pts,mix(dark,accent,.16+.092*k),.65 if k<8 else 1.1)
    # A single circlet balances the moving lower contour.
    cx=start+area*.79; cy=y+h*.22
    c.d.ellipse((int((cx-2.5)*S),int((cy-2.5)*S),int((cx+2.5)*S),int((cy+2.5)*S)),outline=mix(dark,accent,.75),width=1*S)

def draw_stats(c,s,accent):
    header(c,"SYSTEM","LIVE",accent)
    stats=s.get('stats') if isinstance(s.get('stats'),dict) else {}
    for i,(key,name) in enumerate((('cpu','CPU'),('memory','RAM'),('gpu','GPU'))):
        y=25+i*28
        raw=stats.get(key)
        value=num(raw,-1,0,100) if raw is not None else -1
        label=f'{value:.0f}%' if value>=0 else '—'
        c.text(5,y,name,10,MUTED,True); c.text(123-c.width(label,12,True),y-1,label,12,INK,True)
        c.box(5,y+16,118,2,(34,49,53))
        if value>0: c.box(5,y+16,max(1,118*value/100),2,accent)
    temp=num(stats.get('temp'),-100,-20,150)
    c.text(5,114,("TEMP    "+str(round(temp))+" °C") if temp!=-100 else "TEMP    —",8,MUTED)
    return c.out()

def render_frame(snapshot=None, options=None, *, seconds=0., lrc=()):
    """Render one local frame; position/duration and animation seconds are seconds (not µs).
    Missing art, unprovided lines and audio bins are optional; every feature can be disabled.
    """
    s=snapshot if isinstance(snapshot,dict) else {}; o=options if isinstance(options,dict) else {}
    c=Canvas()
    if not o.get('master',True):
        return c.out()
    accent=color(o.get('accent'))
    if o.get('mode')=='stats':
        return draw_stats(c,s,accent) if o.get('stats',True) else c.out()
    if not o.get('music',True):
        return c.out()
    status=s.get('status','Stopped')
    if status not in ('Playing','Paused'):
        header(c,'MUSIC','STANDBY',accent)
        hero(c,23,53,accent,0,None,[],False)
        c.text(5,86,'No playback',14,INK,True); c.text(5,109,'Waiting for a player',9,MUTED)
        return c.out()
    pos=num(s.get('position')); duration=num(s.get('duration'))
    running=status=='Playing' and bool(o.get('animation',True))
    t=num(seconds) if running else 0.
    # With motion disabled even live bins cannot animate. Paused previews freeze.
    bins=s.get('bins') if running else None
    art=s.get('art_image') if o.get('art',True) else None
    # A trusted caller can supply an already-decoded, bounded PIL cover from its worker.
    # Permit only an actual small PIL bitmap here, not a URL resolver object.
    if not isinstance(art,Image.Image) or max(art.size)>512:
        art=read_cover(s.get('art_url')) if o.get('art',True) else None
    lyric=(current_line(lrc,pos) if lrc else clean(s.get('lyric'))) if o.get('lyrics',True) else ''
    track=clean(s.get('title')) or 'Untitled'
    performer=clean(s.get('artist')) or 'Unknown artist'
    header(c,'NOW PLAYING' if status=='Playing' else 'PAUSED',clocklabel(pos),accent)
    hero(c,20,34 if lyric else 52,accent,t,art,bins,o.get('visualizer',True))
    title(c,track,59 if lyric else 78,118,13 if lyric else 14,t,running)
    c.text(5,75 if lyric else 97,ellipsis(c,performer,118,9),9,MUTED)
    if lyric:
        a,b=twolines(c,lyric,115,10)
        c.box(5,89,2,23,accent); c.text(10,89,ellipsis(c,a,112,10,True),10,INK,True)
        if b: c.text(10,103,ellipsis(c,b,112,10,True),10,INK,True)
    c.box(5,120,118,2,(43,57,62))
    if duration>0 and pos>0: c.box(5,120,min(118,max(1,118*pos/duration)),2,accent)
    return c.out()

class PreviewSession:
    """Optional stateful, in-memory 260 ms crossfade between tracks; toggle-off cancels immediately."""
    def __init__(self):
        self.last=None; self.key=None; self.settings=None; self.previous=None; self.start=0.
    def draw(self,snapshot,options=None,*,seconds=0.,lrc=()):
        s=snapshot or {}; o=options or {}
        image=render_frame(s,o,seconds=seconds,lrc=lrc)
        key=(s.get('track_id'),s.get('title'),s.get('artist'),s.get('status')=='Stopped')
        settings=tuple(o.get(k,True) for k in ('master','music','art','lyrics','animation','visualizer','stats'))+(o.get('mode'),)
        transition=all(o.get(k,True) for k in ('master','music','animation')) and (o.get('mode') in ('music',None))
        if not transition or self.settings != settings:
            self.previous=None
        elif self.last is not None and key!=self.key:
            self.previous=self.last; self.start=seconds
        if self.previous is not None:
            phase=max(0.,(seconds-self.start)/.26)
            if phase>=1: self.previous=None
            else: image=Image.blend(self.previous,image,phase*phase*(3-2*phase))
        self.last=image; self.key=key; self.settings=settings
        return image

def export_gif(path, snapshot, options=None, *, seconds=3.0, fps=20, lrc=()):
    """Manually render local .gif only, 1–8 s, 1–30 FPS; never communicates with hardware."""
    p=Path(path)
    if p.suffix.lower()!='.gif': raise ValueError("Output must be a .gif")
    if type(fps) is not int or not 1<=fps<=30 or not isinstance(seconds,(int,float)) or not math.isfinite(seconds) or not 1<=seconds<=8:
        raise ValueError("Expected 1–8 seconds, 1–30 FPS")
    s=dict(snapshot or {}); n=max(1,round(fps*seconds)); start=num(s.get('position')); moving=s.get('status')=='Playing'
    if n>140: raise ValueError('Use at most 140 frames (duration × FPS)')
    rate=num(s.get('rate',1),1,0,16)
    frames=[]
    for i in range(n):
        t=i/fps
        s['position']=min(start+t*rate,num(s.get('duration')) or float('inf')) if moving else start
        frames.append(render_frame(s,options,seconds=t,lrc=lrc))
    # A shared palette prevents a changing quantizer from flickering in playback.
    reference=Image.new('RGB',(128*8,128))
    for j in range(8): reference.paste(frames[round(j*(n-1)/7)],(j*128,0))
    palette=reference.quantize(colors=224)
    indexed=[frame.quantize(palette=palette,dither=Image.Dither.NONE) for frame in frames]
    # GIF frame delay is quantized to centiseconds. Preserve total duration at non-divisor FPS.
    delays=[10*(round((i+1)*100/fps)-round(i*100/fps)) for i in range(n)]
    with tempfile.NamedTemporaryFile(dir=p.parent,suffix='.gif',delete=False) as f: name=f.name
    try:
        indexed[0].save(name,format='GIF',save_all=True,append_images=indexed[1:],duration=delays,loop=0,disposal=1,optimize=False)
        os.replace(name,p)
    finally:
        if os.path.exists(name): os.unlink(name)
    return p

def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    source=ap.add_mutually_exclusive_group(required=True)
    source.add_argument('--demo',action='store_true',help='Original synthetic metadata and lines')
    source.add_argument('--player',action='store_true',help='Read local MPRIS (uses your session bus)')
    output=ap.add_mutually_exclusive_group(required=True)
    output.add_argument('--png',type=Path); output.add_argument('--gif',type=Path)
    ap.add_argument('--lrc',type=Path,help='Optional local UTF-8 time-coded captions')
    ap.add_argument('--no-lyrics',action='store_true'); ap.add_argument('--no-art',action='store_true')
    ap.add_argument('--no-motion',action='store_true'); ap.add_argument('--no-visualizer',action='store_true')
    ap.add_argument('--seconds',type=float,default=3.); ap.add_argument('--fps',type=int,default=20)
    ap.add_argument('--accent',default=ACCENT)
    args=ap.parse_args(argv)
    s=DEMO if args.demo else read_player()
    try:
        lrc=() if args.no_lyrics else (load_lrc(args.lrc) if args.lrc else DEMO_LRC if args.demo else ())
        opts=dict(lyrics=not args.no_lyrics,art=not args.no_art,animation=not args.no_motion,visualizer=not args.no_visualizer,accent=args.accent)
        if args.png:
            render_frame(s,opts,lrc=lrc).save(args.png,format='PNG')
        else:
            export_gif(args.gif,s,opts,seconds=args.seconds,fps=args.fps,lrc=lrc)
    except (ValueError,OSError) as exc: ap.error(str(exc))
if __name__=='__main__':
    main()
