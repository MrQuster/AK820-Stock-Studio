"""Passive Family B discovery, local exports and mock-only transactions.

This module has no device transport. An isolated, opt-in volatile RGB test is
implemented separately in volatile.py.
See evidence/{igor,deddroid}-protocol.md, upstream licenses and tests.
"""
from pathlib import Path
from dataclasses import dataclass
from datetime import datetime
import hashlib, re, threading
from itertools import islice
from typing import Iterable

VERSION="0.3.4"
VID="0c45"; PID="8009"; BCD="0114"
ROWS=[
("esc",1),("f1",2),("f2",3),("f3",4),("f4",5),("f5",6),("f6",7),("f7",8),("f8",9),("f9",10),("f10",11),("f11",12),("f12",13),("delete",119),
("grave",19),("1",20),("2",21),("3",22),("4",23),("5",24),("6",25),("7",26),("8",27),("9",28),("0",29),("minus",30),("equal",31),("backspace",103),("home",117),
("tab",37),("q",38),("w",39),("e",40),("r",41),("t",42),("y",43),("u",44),("i",45),("o",46),("p",47),("lbracket",48),("rbracket",49),("backslash",67),("pgup",118),
("caps",55),("a",56),("s",57),("d",58),("f",59),("g",60),("h",61),("j",62),("k",63),("l",64),("semicolon",65),("quote",66),("enter",85),("pgdn",121),
("lshift",73),("z",74),("x",75),("c",76),("v",77),("b",78),("n",79),("m",80),("comma",81),("period",82),("slash",83),("rshift",84),("up",101),
("lctrl",91),("win",92),("lalt",93),("space",94),("ralt",95),("fn",96),("rctrl",98),("left",99),("down",100),("right",102)]
KEYS=dict(ROWS)
FN_LOCKED={1,103,117,67,92,119,96}

class ProtocolError(RuntimeError): pass
class Stopped(ProtocolError): pass

@dataclass(frozen=True)
class Report:
    page:int; usage:int; bits:tuple[int,int,int]; numbered:bool
def applications(data:bytes)->list[Report]:
    """Port of the previous Studio's deliberately strict passive descriptor parser."""
    if len(data)>4096: raise ProtocolError("HID descriptor too long")
    out=[]; page=width=count=depth=pos=0; usage=None; numbered=False
    while pos<len(data):
        header=data[pos]; pos+=1; size=(0,1,2,4)[header&3]
        if pos+size>len(data): raise ProtocolError("Truncated descriptor")
        v=int.from_bytes(data[pos:pos+size],"little"); pos+=size; tag=header&0xfc
        if tag in (0xfc,0xa4,0xb4): raise ProtocolError("Unsupported descriptor item")
        if tag==4: page=v
        elif tag==8: usage=v
        elif tag==0x74: width=v
        elif tag==0x94: count=v
        elif tag==0x84: numbered=True
        elif tag==0xa0:
            if depth==0:
                if v!=1 or usage is None: raise ProtocolError("No application collection")
                out.append([usage>>16 if usage>65535 else page,usage&65535,[0,0,0]])
            depth+=1
        elif tag==0xc0:
            depth-=1
            if depth<0: raise ProtocolError("Malformed collection")
        elif tag in (0x80,0x90,0xb0):
            if depth==0 or not width or not count: raise ProtocolError("Invalid report")
            out[-1][2][(0x80,0x90,0xb0).index(tag)]+=width*count
        if header&12==0: usage=None
    if depth or not out: raise ProtocolError("Malformed descriptor")
    return [Report(p,u,tuple(b),numbered) for p,u,b in out]

CONFIG=Report(0xff13,1,(512,512,512),False)
SCREEN=Report(0xff68,0x61,(512,32768,0),False)
@dataclass(frozen=True)
class Endpoint:
    port: str
    fingerprint: str
    # The digest is diagnostic, not a credential or authority to send reports.
    descriptor_sha256: str
    report_sha256: tuple[str, ...]
    capture_matches: bool = False

def _read_attr(path, limit):
    with path.open("rb") as f:
        value = f.read(limit + 1)
    if not value or len(value) > limit:
        raise ProtocolError("Empty or oversized sysfs attribute")
    return value

def _attr(path, key):
    return _read_attr(path / key, 256).decode("ascii").strip()

def _bus_item(item):
    return re.fullmatch(r"[1-9]\d*-\d+(?:\.\d+)*", item.name) is not None

def _descriptor_blob(item):
    # Linux concatenates the device and all configuration descriptors. Validate
    # the envelope before hashing; this is not a claim of a production-board ID.
    blob = _read_attr(item / "descriptors", 65535)
    if len(blob) < 27 or blob[:2] != b"\x12\x01" or blob[8:14] != bytes.fromhex("450c09801401"):
        raise ProtocolError("Device descriptor disagrees with sysfs")
    if blob[17] != 1 or blob[18:20] != b"\x09\x02" or blob[22] != 4:
        raise ProtocolError("Expected one four-interface configuration")
    if int.from_bytes(blob[20:22], "little") != len(blob)-18:
        raise ProtocolError("Invalid USB configuration length")
    if blob[23]!=1: raise ProtocolError("Unexpected USB configuration value")
    # Match binary interface/HID report lengths to each corresponding sysfs
    # child. Extra alternates and malformed config TLVs are not silently ignored.
    lengths={}; iface=None; cursor=27
    while cursor < len(blob):
        size, kind = (blob[cursor:cursor+2] if cursor+2<=len(blob) else (0,0))
        if size<2 or cursor+size>len(blob): raise ProtocolError("Invalid USB descriptor length")
        node=blob[cursor:cursor+size]; cursor+=size
        if kind==4:
            if size!=9 or node[3]!=0 or node[5]!=3 or node[2] not in range(4) or node[2] in lengths:
                raise ProtocolError("Unexpected USB interface record")
            iface=node[2]; lengths[iface]=None
        elif kind==0x21:
            if (iface is None or lengths[iface] is not None or size<9 or size!=6+3*node[5]
                    or len([1 for j in range(6,size,3) if node[j]==0x22])!=1):
                raise ProtocolError("Unexpected HID class descriptor")
            j=next(j for j in range(6,size,3) if node[j]==0x22)
            lengths[iface]=int.from_bytes(node[j+1:j+3],"little")
    if set(lengths)!=set(range(4)) or any(n is None or not 1<=n<=4096 for n in lengths.values()):
        raise ProtocolError("Incomplete HID descriptor lengths")
    return blob, lengths

# A photo identifies the board. USB can identify a matching layout or capture,
# never confirm the PCB model/V02 by itself. Filled only from archived evidence.
CAPTURE_USB_SHA256 = None
CAPTURE_HID_SHA256 = ()

def _inspect(item):
    if (tuple(_attr(item,k).lower() for k in ("idVendor","idProduct","bcdDevice")) != (VID,PID,BCD)
            or _attr(item,"product") != "AK820" or int(_attr(item,"bNumInterfaces")) != 4):
        return None
    blob, lengths = _descriptor_blob(item)
    by_index = {}
    for iface in item.iterdir():
        if not iface.name.startswith(item.name+":"): continue
        index = int(_attr(iface,"bInterfaceNumber"),16)
        if (index not in range(4) or index in by_index or int(_attr(iface,"bInterfaceClass"),16)!=3
                or iface.name != f"{item.name}:1.{index}"):
            raise ProtocolError("Unexpected composite interface topology")
        hids = [p for p in iface.iterdir() if re.fullmatch(r"0003:0C45:8009\.[0-9A-F]+",p.name.upper())]
        if len(hids) != 1: raise ProtocolError("Missing or duplicate wired HID")
        raw = _read_attr(hids[0]/"report_descriptor",4096)
        if len(raw)!=lengths[index]: raise ProtocolError("Mismatched report descriptor length")
        parsed = applications(raw)
        if index >= 2:
            if parsed != [[SCREEN],[CONFIG]][index-2]:
                raise ProtocolError("Unrecognised vendor interface")
        elif (any(r.page in (0xff13,0xff60,0xff67,0xff68) for r in parsed)
                or index==0 and not any((r.page,r.usage)==(1,6) for r in parsed)):
            raise ProtocolError("Unexpected input interface")
        by_index[index] = raw
    if set(by_index) != set(range(4)): raise ProtocolError("Incomplete interface set")
    digest=hashlib.sha256(b"AK820-observed-v1\x00"+blob)
    for idx in range(4):
        raw=by_index[idx]
        digest.update(bytes([idx])+len(raw).to_bytes(2,"big")+raw)
    usb=hashlib.sha256(blob).hexdigest()
    hids=tuple(hashlib.sha256(by_index[i]).hexdigest() for i in range(4))
    pinned=(usb==CAPTURE_USB_SHA256 and hids==CAPTURE_HID_SHA256)
    return Endpoint(item.name,digest.hexdigest(),usb,hids,pinned)

def discover(root=Path("/sys/bus/usb/devices")):
    """Read sysfs descriptors only. A matching candidate grants NO device access."""
    try: items=sorted(Path(root).iterdir())
    except OSError: return []
    result=[]
    for item in items:
        if not _bus_item(item): continue
        try: endpoint=_inspect(item)
        except (OSError,ValueError,ProtocolError): continue
        if endpoint is not None: result.append(endpoint)
    return result

def diagnose(root=Path("/sys/bus/usb/devices")):
    """JSON-safe passive status. Ambiguous matches are never auto-selected."""
    matches=discover(root)
    return {"device_writes":False, "battery_percent":None,
            "family_b_candidates":len(matches),
            "status":"absent" if not matches else "ambiguous" if len(matches)>1 else "capture-match" if matches[0].capture_matches else "descriptor-candidate",
            "ports":[{"port":e.port,"fingerprint":e.fingerprint,"capture_matches":e.capture_matches,
                      "usb_descriptor_sha256":e.descriptor_sha256,"hid_report_sha256":list(e.report_sha256)}
                      for e in matches]}

def capabilities():
    return {"version":VERSION, "physical_writes":False, "physical_writes_by_default":False, "physical_reads":"passive-sysfs-only",
            "usb_rgb":"documented transient frames; offline simulation and separate opt-in test",
            "optional_device_write":"explicit volatile RGB test/session or manual imported LCD GIF replacement", "clock":"simulated",
            "tft":"offline-128x128-export; explicit one-time 1.14 photo/GIF slot upload; no live transport", "keymaps":"local draft",
            "macros":"local only", "knob":"not verified", "firmware":"not available",
            "wireless":"not configured", "power":"not measured"}

def command(op,arg=0,count=0)->bytes:
    if not all(type(x) is int for x in (op,arg,count)): raise ValueError("Integral fields required")
    # Exact mock transcript envelopes; no raw/hardware transport, profile saves
    # or erase operations. 0x72 mode 3 is the documented imported-GIF capture.
    if not ((op==0x18 and arg==0 and count in (0,1)) or (op==0x02 and arg==count==0)
            or (op==0x20 and arg==0 and count==8) or (op==0x28 and arg==0 and count==1)
            or (op==0x72 and arg==3 and 9<=count<=1121 and count%8==1)):
        raise ProtocolError("Unsupported simulated command")
    out=bytearray(64); out[:3]=bytes((4,op,arg)); out[8:10]=count.to_bytes(2,"little")
    return bytes(out)
def chunks(data,n=64):
    if n<=0: raise ProtocolError("Invalid length")
    return [data[k:k+n].ljust(n,b"\0") for k in range(0,len(data),n)]
def rgb(value):
    if isinstance(value,str):
        v=value.removeprefix("#")
        if not re.fullmatch(r"[a-fA-F0-9]{6}",v): raise ValueError("RGB hex must be exactly 6 digits")
        return bytes.fromhex(v)
    if len(value)!=3 or any(type(x)!=int or not 0<=x<=255 for x in value): raise ValueError("RGB")
    return bytes(value)
def live_frame(colors):
    if set(colors)-set(KEYS): raise ValueError("Unknown key")
    out=bytearray()
    for name,index in ROWS:
        out+=bytes([index])+rgb(colors.get(name,"000000"))
    if len(out)>512: raise ProtocolError("Too many keys")
    return bytes(out).ljust(512,b"\0")
def saved_colors(colors):
    if set(colors)-set(KEYS): raise ValueError("Unknown key")
    out=bytearray(576)
    for name,index in ROWS:
        out[index*4:index*4+4]=bytes([index])+rgb(colors.get(name,"000000"))
    out[-2:]=b"\xaa\x55"; return bytes(out)
def clock_packet(now:datetime):
    if not 2000<=now.year<=2099: raise ValueError("RTC year")
    p=bytearray(64); p[1:9]=bytes([1,0x5a,now.year-2000,now.month,now.day,now.hour,now.minute,now.second]); p[10]=(now.weekday()+1)%7; p[-2:]=b"\xaa\x55"
    return bytes(p)
def remap_table(mapping,fn=False):
    """Local draft only: a full snapshot could erase existing remaps."""
    out=bytearray(576)
    for name,rec in mapping.items():
        if name not in KEYS or name=="fn" or (fn and KEYS[name] in FN_LOCKED): raise ValueError("Reserved key")
        if len(rec)!=4 or rec[0]!=2 or not 4<=rec[2]<=0x65 or rec[3]!=0 or not 0<=rec[1]<=255: raise ValueError("Only normal HID usages + modifier mask in local editor")
        i=4*KEYS[name]; out[i:i+4]=bytes(rec)
    out[-2:]=b"\xaa\x55"; return bytes(out)
def encode_screen(frames:Iterable, delays:Iterable[int]):
    # Bound even caller-provided generators before decoding the pixel buffer.
    frames=list(islice(frames,141)); delays=list(islice(delays,141))
    if not 1<=len(frames)<=140 or len(delays)!=len(frames): raise ValueError("1–140 frames")
    header=bytearray(b"\xff"*256); header[0]=len(frames)
    body=bytearray()
    for i,(frame,ms) in enumerate(zip(frames,delays)):
        if frame.size!=(128,128) or type(ms) is not int or not 2<=ms<=510: raise ValueError("128×128 / 2–510 ms")
        header[1+i]=max(1,min(255,(ms+1)//2))
        surface=frame.convert("RGB")
        pixels=surface.get_flattened_data() if hasattr(surface,"get_flattened_data") else surface.getdata()
        for r,g,b in pixels:
            body.extend(((r>>3)<<11 | (g>>2)<<5 | (b>>3)).to_bytes(2,"little"))
    body=bytes(header+body); n=(len(body)+4095)//4096
    if n!=len(frames)*8+1: raise AssertionError("Bad block count")
    return body.ljust(n*4096,b"\xff")

class Mock:
    """Bounded, in-memory transcript. Acks are synthetic, not hardware readings."""
    def __init__(self,fail_at=None):
        self.log=[]; self.fail_at=fail_at; self.sent=0; self.closed=False
    def _append(self,entry):
        if len(self.log)>=2048: del self.log[:1024]
        self.log.append(entry)
    def send(self,packet,output=False):
        if self.closed: raise ProtocolError("Closed simulated link")
        if self.sent==self.fail_at: raise ProtocolError("Simulated disconnect")
        if len(packet)!=(4096 if output else 64): raise ProtocolError("Invalid report length")
        self._append(("output" if output else "feature",bytes(packet))); self.sent+=1
    def ack(self,op):
        if self.closed: raise ProtocolError("Closed simulated link")
        self._append(("ack",op))
        return bytes((4,op,0,1))+bytes(60)
    def close(self): self.closed=True

class Engine:
    """Typed workflows, in memory only. If interrupted, start a new mock session."""
    def __init__(self,transport,stop=None):
        if type(transport) is not Mock: raise ProtocolError("Only the in-memory simulator is supported")
        self.io=transport; self.stop=stop or threading.Event(); self._lock=threading.Lock(); self.failed=False
    def _check(self):
        if self.failed or self.stop.is_set(): raise Stopped("Stopped before next simulated report")
    def _raw(self,p,output=False):
        self._check(); self.io.send(p,output=output)
    def _cmd(self,op,arg=0,count=0):
        self._raw(command(op,arg,count)); self._check()
        a=self.io.ack(op)
        if len(a)!=64 or a[:2]!=bytes((4,op)) or a[3]!=1: raise ProtocolError("Invalid mock reply")
    def _run(self,action):
        if not self._lock.acquire(False): raise ProtocolError("A transaction is already in progress")
        try:
            self._check(); action()
        except BaseException:
            self.failed=True
            raise
        finally: self._lock.release()
    def clock(self,now):
        packet=clock_packet(now)
        def transaction():
            self._cmd(0x18,count=1); self._cmd(0x28,count=1); self._raw(packet); self._cmd(0x02)
        self._run(transaction)
    def live(self,colors):
        packets=chunks(live_frame(colors))
        def transaction():
            self._cmd(0x20,count=8)
            for p in packets: self._raw(p)
            self._cmd(0x02)
        self._run(transaction)
    def screen_simulate(self,payload):
        if not isinstance(payload,bytes) or len(payload)%4096 or not 9<=len(payload)//4096<=1121: raise ValueError("Invalid screen data")
        n=len(payload)//4096; count=payload[0]
        if n!=count*8+1 or not 1<=count<=140: raise ValueError("Invalid frame count")
        if (0 in payload[1:1+count] or payload[1+count:256]!=b"\xff"*(255-count)
                or payload[256+32768*count:]!=b"\xff"*(4096-256)):
            raise ValueError("Invalid screen header, timing or tail padding")
        def transaction():
            self._cmd(0x18); self._cmd(0x72,arg=3,count=n)
            for i in range(n): self._raw(payload[i*4096:(i+1)*4096],True)
            self._cmd(0x02)
        self._run(transaction)

def _main():
    import argparse, json
    parser=argparse.ArgumentParser(description="AK820 stock: passive USB info and offline simulation")
    parser.add_argument("action",choices=("info","probe","simulate-rgb"))
    parser.add_argument("--color",default="#2dd4bf",help="simulate-rgb: same RRGGBB for all 81 keys")
    a=parser.parse_args()
    if a.action=="probe": data=diagnose()
    elif a.action=="info": data=capabilities()
    else:
        sim=Mock()
        try: Engine(sim).live(dict.fromkeys(KEYS,a.color))
        except ValueError as e: parser.error(str(e))
        data={"simulated":True,"key_count":len(KEYS),"feature_reports":sim.sent,
              "device_writes":0,"color":a.color,"frame_bytes":512}
    print(json.dumps(data,ensure_ascii=False))

if __name__=="__main__": _main()
