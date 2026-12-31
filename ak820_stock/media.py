"""Host-only media previews and telemetry. Never issues USB commands."""
import os, re, json, time, math, subprocess, bisect, struct
from pathlib import Path
from dataclasses import dataclass
from urllib.parse import urlsplit, unquote
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageSequence

PALETTE=("#ff9169","#81e3c6","#87abff","#e39ef9","#ffd761")
def run(args,timeout=1.0):
    try:
        return subprocess.check_output(args,timeout=timeout,stderr=subprocess.DEVNULL,text=True).strip()
    except (OSError,subprocess.SubprocessError,UnicodeError): return ""
def font(size):
    for path in ("/usr/share/fonts/TTF/DejaVuSans.ttf","/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf","/usr/share/fonts/noto/NotoSans-Regular.ttf"):
        try: return ImageFont.truetype(path,size)
        except OSError: pass
    return ImageFont.load_default()
def fit_text(draw,text,f,width):
    text=str(text).replace("\n"," ").replace("\r"," ")[:256]
    while text and draw.textlength(text,font=f)>width: text=text[:-1]
    # preserve full text when possible; append ellipsis only if we actually clipped
    return text
def marquee(draw,text,x,y,width,f,fill,phase,animate=True):
    s=str(text).replace("\n"," ").replace("\r"," ")[:256]; w=draw.textlength(s,font=f)
    if w<=width or not animate:
        draw.text((x,y),fit_text(draw,s,f,width),font=f,fill=fill)
        return
    strip=Image.new("RGBA",(width,18),(0,0,0,0)); d=ImageDraw.Draw(strip)
    a=phase*20
    travel=int(w)+20
    offset=max(0,int(a)% (travel+30)-15); d.text((-offset,0),s,font=f,fill=fill); d.text((travel-offset,0),s,font=f,fill=fill)
    return strip

@dataclass
class Track:
    title:str=""; artist:str=""; art_url:str=""; status:str=""; position:float=0.; length:float=0.; updated:float=0.
    @property
    def playing(self): return self.status=="Playing"
    def at(self):
        return max(0.,self.position+(time.monotonic()-self.updated if self.playing and self.updated else 0.))

# Legacy readers/preview entry points share the current verified renderer.
from . import ak820_music as _display

def query_track():
    s=_display.read_player()
    return Track(s.get("title",""),s.get("artist",""),s.get("art_url",""),s.get("status","Stopped"),s.get("position",0.),s.get("duration",0.),time.monotonic())

def read_art(url):
    return _display.read_cover(url)

class LRC:
    def __init__(self,path=None):
        self.records=_display.load_lrc(path) if path else ()
        self.times=[p[0] for p in self.records]
        self.lines=[p[1] for p in self.records]
    def line(self,t): return _display.current_line(self.records,t)

def render_music(track,art=None,lrc=None,lyrics=False,animation=True,phase=0.,accent="#79e5d1",position=None):
    return _display.render_frame(dict(status=track.status,title=track.title,artist=track.artist,
        art_image=art,position=track.at() if position is None else position,duration=track.length),
        dict(lyrics=lyrics,animation=animation,accent=accent),seconds=phase,
        lrc=lrc.records if lrc is not None else ())

class Stats:
    def __init__(self): self.last=None
    def read(self):
        cpu=None; ram=None; gpu=None
        try:
            arr=list(map(int,Path("/proc/stat").read_text().splitlines()[0].split()[1:]))
            total=sum(arr[:8]); idle=arr[3]+arr[4]
            if self.last:
                dt=total-self.last[0]; di=idle-self.last[1]
                if dt>0: cpu=max(0,min(100,round((dt-di)*100/dt)))
            self.last=(total,idle)
        except (OSError,ValueError,IndexError): pass
        try:
            m=dict((l.split(":")[0],int(l.split()[1])) for l in Path("/proc/meminfo").read_text().splitlines() if len(l.split())>=2)
            ram=round(100*(m["MemTotal"]-m["MemAvailable"])/m["MemTotal"])
        except (OSError,ValueError,KeyError,ZeroDivisionError): pass
        for p in Path("/sys/class/drm").glob("card[0-9]*/device/gpu_busy_percent"):
            try:
                v=int(p.read_text().strip())
                if 0<=v<=100: gpu=v; break
            except (OSError,ValueError): continue
        return (cpu,gpu,ram)

def render_stats(values,accent="#79e5d1"):
    return _display.render_frame({"stats":dict(zip(("cpu","gpu","memory"),values))},{"mode":"stats","accent":accent})

def load_gif(path):
    # Bounded source bytes *and* cumulative decoded pixels. No streams, FIFOs,
    # HTTP, external delegate commands or arbitrary Pillow document plugins.
    import io
    data=_display.read_regular(path,16*1024*1024)
    frames=[]; delays=[]; pixels=0
    with Image.open(io.BytesIO(data),formats=('GIF','PNG','JPEG','WEBP','BMP')) as im:
        for idx in range(141):
            try: im.seek(idx)
            except EOFError: break
            area=im.width*im.height; pixels+=area
            if idx>=140 or area>16_000_000 or pixels>64_000_000:
                raise ValueError("Лимит: 140 кадров, 16 Мп на кадр и 64 Мп за файл")
            f=ImageOps.contain(im.convert('RGBA'),(128,128),Image.Resampling.LANCZOS)
            bg=Image.new('RGBA',(128,128),(0,0,0,255)); bg.alpha_composite(f,((128-f.width)//2,(128-f.height)//2))
            frames.append(bg.convert('RGB'))
            delays.append(max(10,min(60000,int(im.info.get('duration',100) or 100))))
    return frames,delays

def save_gif(path,frames,delays):
    import os,tempfile
    p=Path(path)
    if p.suffix.lower()!='.gif' or not frames or len(frames)!=len(delays) or len(frames)>140:
        raise ValueError("Expected .gif and 1–140 frames")
    if any(f.size!=(128,128) for f in frames) or any(type(x) is not int or not 2<=x<=60000 for x in delays):
        raise ValueError("Expected 128×128 frames and valid millisecond timings")
    with tempfile.NamedTemporaryFile(suffix='.gif',dir=p.parent,delete=False) as out: tmp=out.name
    try:
        frames[0].save(tmp,format='GIF',save_all=True,append_images=frames[1:],duration=delays,loop=0)
        os.replace(tmp,p)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def theme_accent(path=None):
    paths=[Path(path)] if path else [Path.home()/".config/matugen/generated/colors.json",Path.home()/".cache/matugen/colors.json",Path.home()/".cache/wal/colors.json"]
    for p in paths:
        try:
            if p.stat().st_size>256*1024: continue
            data=json.loads(p.read_text())
            vals=[data.get("primary"),data.get("colors",{}).get("primary"),data.get("colors",{}).get("color1")]
            vals += [data.get("colors",{}).get("dark",{}).get("primary")]
            for v in vals:
                if isinstance(v,dict): v=v.get("default") or v.get("color")
                if isinstance(v,str) and re.fullmatch(r"#[\da-fA-F]{6}",v): return v
        except (OSError,ValueError,TypeError,AttributeError): continue
    return None
def focused_app():
    s=run(["hyprctl","activewindow","-j"])
    try:
        d=json.loads(s)
        return str(d.get("class") or d.get("initialClass") or "")[:128]
    except (ValueError,TypeError,AttributeError): return ""

class AudioMonitor:
    """Optional Pulse/PipeWire sink monitor only. No mic, no recording, no shell."""
    def __init__(self): self.proc=None; self.level=0.
    def start(self):
        if self.proc: return True
        sink=run(["pactl","get-default-sink"])
        source=sink+".monitor"
        # Never infer a source that is not actually in the sink-monitor list.
        entries=[line.split("\t") for line in run(["pactl","list","short","sources"]).splitlines()]
        if not sink or not any(len(e)>1 and e[1]==source for e in entries): return False
        try:
            self.proc=subprocess.Popen(["parec","--raw","--device="+source,"--format=s16le","--channels=1","--rate=8000","--latency-msec=100"],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            os.set_blocking(self.proc.stdout.fileno(),False)
            return True
        except OSError: self.proc=None; return False
    def tick(self):
        if not self.proc: return 0.
        if self.proc.poll() is not None: self.stop(); return 0.
        try: data=os.read(self.proc.stdout.fileno(),8192)
        except (OSError,BlockingIOError): data=b""
        if len(data)>1:
            n=len(data)//2; vals=struct.unpack("<"+"h"*n,data[:n*2]); v=min(1,math.sqrt(sum(x*x for x in vals)/n)/12000)
            self.level=.7*self.level+.3*v
        return self.level
    def stop(self):
        if self.proc:
            self.proc.terminate()
            try: self.proc.wait(timeout=.5)
            except subprocess.TimeoutExpired: self.proc.kill(); self.proc.wait()
            if self.proc.stdout: self.proc.stdout.close()
            self.proc=None
        self.level=0.
