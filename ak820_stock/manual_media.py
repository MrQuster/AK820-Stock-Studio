"""Explicit, persistent stock LCD media import. NEVER a firmware programmer.

A separate, once-authorized session, with the exact observed USB enumeration
and both vendor HID descriptors checked before sending any report.
Protocol references: evidence/MEDIA-1.14.md. No automated refresh, retry,
slot selection, firmware access, bootloader commands, or arbitrary report API.
"""
import contextlib
from dataclasses import dataclass
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import secrets
import select
import stat
import subprocess
import sys
import tempfile
import threading
import time

if __package__:
    from . import stock, volatile
else:
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from ak820_stock import stock, volatile

_MAX_FRAMES=140
_HEADER=256
_FRAME=32768
_BLOCK=4096
_TAIL=_BLOCK-_HEADER
_MAX_PAYLOAD=(_MAX_FRAMES*8+1)*_BLOCK
_AUTH_SECONDS=180
_BLOCK_INTERVAL=.153
_ACK_TIMEOUT=.3
_WATCHDOG=8.
_registry={}
_failed=set()
_active=False
_lock=threading.Lock()

@dataclass(frozen=True,slots=True)
class Plan:
    fingerprint: str
    instance: str
    frames: int
    blocks: int
    sha256: str
    byte_count: int
    estimated_seconds: int
    expires: float
    payload: bytes
    _nonce: str

def _validated(payload):
    # Existing offline format pads with FF (igor captured import). For the
    # explicitly verified 1.14 path, retain the header and pixels and use the
    # precise zero tail padding of ak820ctl::upload_image.
    if not isinstance(payload,bytes) or not 9*_BLOCK<=len(payload)<=_MAX_PAYLOAD:
        raise ValueError("Ожидается полный RGB565-пакет из 1–140 кадров")
    frames=payload[0]; blocks=frames*8+1
    if not 1<=frames<=_MAX_FRAMES or len(payload)!=blocks*_BLOCK:
        raise ValueError("Неверное число кадров/блоков")
    if 0 in payload[1:1+frames] or payload[1+frames:256]!=b"\xff"*(255-frames):
        raise ValueError("Неправильный заголовок анимации")
    tail=payload[-_TAIL:]
    if tail not in (bytes(_TAIL),b"\xff"*_TAIL):
        raise ValueError("Неканоническое заполнение последнего блока")
    return payload[:-_TAIL]+bytes(_TAIL)

def _locate(fingerprint):
    # Reuse the full four-interface identity check and exact runtime pin from
    # the live RGB path. IF2 is discovered independently on the SAME ancestor.
    cfg=volatile._locate(fingerprint)
    endpoint,_,_,instance=cfg
    usb=volatile.BUS/endpoint.port
    iface=usb/(endpoint.port+":1.2")
    hids=[h for h in iface.iterdir() if re.fullmatch(r"0003:0C45:8009\.[0-9A-F]+",h.name.upper())]
    if len(hids)!=1: raise stock.ProtocolError("Неоднозначный интерфейс FF68")
    hid=hids[0]; raws=[r for r in (hid/"hidraw").iterdir() if re.fullmatch(r"hidraw[0-9]+",r.name)]
    if len(raws)!=1: raise stock.ProtocolError("Не найден единственный узел FF68")
    raw=raws[0]
    if (volatile.CLASS/raw.name/"device").resolve(strict=True)!=hid.resolve(strict=True):
        raise stock.ProtocolError("Путь FF68 изменился")
    mm=stock._attr(raw,"dev")
    if not re.fullmatch(r"\d+:\d+",mm) or raw.name==cfg[1] or mm==cfg[2]:
        raise stock.ProtocolError("FF68 и FF13 должны быть разными узлами одного устройства")
    if volatile._locate(fingerprint)!=cfg:
        raise stock.ProtocolError("USB изменился при проверке")
    return cfg,(endpoint,raw.name,mm,instance)

def permission_status(fingerprint):
    """Passive preflight; no device-node open, read or write."""
    cfg,data=_locate(fingerprint)
    def rw(x):
        try:
            p=volatile.DEV/x[1]; st=p.lstat()
            return stat.S_ISCHR(st.st_mode) and not p.is_symlink() and f"{os.major(st.st_rdev)}:{os.minor(st.st_rdev)}"==x[2] and os.access(p,os.R_OK|os.W_OK)
        except OSError: return False
    return {"config_rw":rw(cfg),"data_rw":rw(data),"instance":cfg[3]}

def prepare(fingerprint,payload):
    payload=_validated(payload)
    permissions=permission_status(fingerprint)
    if not (permissions["config_rw"] and permissions["data_rw"]):
        raise stock.ProtocolError("Нет доступа к обоим vendor HID (FF13/FF68). Не запускайте Studio с sudo.")
    instance=permissions["instance"]; blocks=len(payload)//_BLOCK
    now=time.monotonic()
    plan=Plan(fingerprint,instance,payload[0],blocks,hashlib.sha256(payload).hexdigest(),
              len(payload),int(blocks*.40+4),now+_AUTH_SECONDS,payload,secrets.token_hex(24))
    with _lock:
        if _active: raise stock.ProtocolError("Другой импорт ещё выполняется")
        if instance in _failed: raise stock.ProtocolError("Предыдущая передача прервалась. Переподключите устройство и проверьте обычные клавиши.")
        for key,value in list(_registry.items()):
            if value.expires<=now: del _registry[key]
        # One freshly reviewed import plan at a time; a new preview invalidates
        # older confirmation objects regardless of their expiry.
        _registry.clear(); _registry[plan._nonce]=plan
    return plan

def _set_feature(fd,payload):
    assert len(payload)==64
    b=bytearray(b"\x00"+payload)
    if fcntl.ioctl(fd,volatile._ioc(3,6,65),b,True)!=65:
        raise stock.ProtocolError("Неполный управляющий отчёт")

def _feature_ack(fd,cmd,guard):
    # Exact V1.14 implementation performs one GET_REPORT handshake. It
    # documents echo/no-status responses, so a full matching echo is not
    # failure, but never a claim of changed physical state.
    time.sleep(.035); guard()
    b=bytearray(65)
    n=fcntl.ioctl(fd,volatile._ioc(3,7,65),b,True)
    if n==64: data=bytes(b[:64])
    elif n==65 and b[0]==0: data=bytes(b[1:])
    else: raise stock.ProtocolError("Неполный ответ FF13")
    if data==cmd: return False
    if (data[:2]==cmd[:2] and data[2] in (0,cmd[2]) and data[4:8]==bytes(4)):
        if data[3]==1:return True
        if data[3]==0 and data[8:]==cmd[8:]:return False
        raise stock.ProtocolError("Клавиатура отклонила или не подтвердила управляющую команду")
    raise stock.ProtocolError("Неожиданный ответ FF13")

def _data_ack(fd,guard):
    # The exact V1.14 code waits up to 300 ms for an interrupt input report
    # after each output and explicitly tolerates no report. Other Family B
    # firmware is known to use 01 5A 02, but absence of THAT signature is not
    # a V1.14 rejection. We do not retry, and any actual read error or short
    # report aborts the entire transfer. Never GET_FEATURE on FF68.
    end=time.monotonic()+_ACK_TIMEOUT
    p=select.poll(); p.register(fd,select.POLLIN|select.POLLERR|select.POLLHUP|select.POLLNVAL)
    for _ in range(32):
        guard(); remaining=end-time.monotonic()
        if remaining<=0: break
        rr=p.poll(min(30,max(1,int(remaining*1000))))
        guard()
        for _,events in rr:
            if events&(select.POLLERR|select.POLLHUP|select.POLLNVAL):
                raise stock.ProtocolError("FF68 отключён")
            if events&select.POLLIN:
                data=os.read(fd,64)
                if data==b"\x01\x5a\x02":return True
                if len(data)!=64: raise stock.ProtocolError("Неполный ответ FF68")
                return data[:3]==b"\x01\x5a\x02"
    return False

def _command_packet(op,arg=0,blocks=0):
    # Exact envelope and ordering are fixed by _transfer. V1.14-tested slot
    # 1; the end-of-media-session F0 is not exposed to callers or used on fail.
    if (op,arg,blocks) not in ((0x18,0,0),(0x02,0,0),(0xf0,0,0)) and not (op==0x72 and arg==1 and 9<=blocks<=1121 and blocks%8==1):
        raise stock.ProtocolError("Команда не относится к импорту изображения")
    out=bytearray(64); out[:3]=bytes((4,op,arg));out[8:10]=blocks.to_bytes(2,"little")
    return bytes(out)

def _transfer(cfg,disp,payload,guard,progress):
    payload=_validated(payload); blocks=len(payload)//_BLOCK
    def command(op,arg=0,n=0):
        guard(); time.sleep(.035); guard()
        pkt=_command_packet(op,arg,n)
        _set_feature(cfg,pkt); _feature_ack(cfg,pkt,guard)
    command(0x18);command(0x72,1,blocks)
    for i in range(blocks):
        # Linux hidraw report-ID prefix is synthetic, matching hidapi.
        # No 27/28-byte trailer and no if3 output reports.
        guard()
        started=time.monotonic()
        if os.write(disp,b"\x00"+payload[i*_BLOCK:(i+1)*_BLOCK])!=_BLOCK+1:
            raise stock.ProtocolError("Неполный блок изображения; повтор запрещён")
        _data_ack(disp,guard)
        progress(i+1,blocks)
        # A minimum 35 ms after reading/awaiting the response, as tested in 1.14.
        remain=max(.035,_BLOCK_INTERVAL-(time.monotonic()-started))
        if remain>0: time.sleep(remain)
    command(0x02)
    command(0xf0)
    guard()

@contextlib.contextmanager
def _open_node(spec,index):
    endpoint,name,major_minor,instance=spec
    fd=os.open(volatile.DEV/name,os.O_RDWR|os.O_NONBLOCK|os.O_CLOEXEC|os.O_NOFOLLOW)
    try:
        st=os.fstat(fd)
        if not stat.S_ISCHR(st.st_mode) or f"{os.major(st.st_rdev)}:{os.minor(st.st_rdev)}"!=major_minor:
            raise stock.ProtocolError("USB-узел заменился")
        try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as e:
            if e.errno in (errno.EWOULDBLOCK,errno.EAGAIN):
                raise stock.ProtocolError("Закройте другое управление клавиатурой и RGB-сеанс") from e
            raise
        volatile._fd_attest(fd,endpoint.report_sha256[index])
        yield fd
    finally: os.close(fd)

def _worker(msg,payload):
    if not sys.platform.startswith("linux") or platform.machine().lower() not in ("x86_64","amd64") or os.geteuid()==0:
        raise stock.ProtocolError("Только Linux x86_64 без sudo")
    if set(msg)!={"fingerprint","instance","sha256","byte_count","nonce","parent","consent"} or msg["consent"]!="replace-stock-media-once" or msg["parent"]!=os.getppid():
        raise stock.ProtocolError("Нет явного согласия")
    actual=_validated(payload)
    if actual!=payload or msg["byte_count"]!=len(payload) or hashlib.sha256(payload).hexdigest()!=msg["sha256"]:
        raise stock.ProtocolError("Медиа изменилось после подтверждения")
    first=_locate(msg["fingerprint"])
    if first[0][3]!=msg["instance"]: raise stock.ProtocolError("Клавиатура переподключена до старта")
    def guard():
        if os.getppid()!=msg["parent"]: raise stock.Stopped("Приложение закрыто")
    with _open_node(first[0],3) as cfg, _open_node(first[1],2) as disp:
        guard()
        if _locate(msg["fingerprint"])!=first: raise stock.ProtocolError("Устройство изменилось до записи")
        def progress(sent,total):
            print(f"P {sent} {total}",flush=True)
        print("START",flush=True)
        _transfer(cfg,disp,payload,guard,progress)
    print("DONE "+msg["sha256"],flush=True)

def _child():
    head=sys.stdin.buffer.readline(4097)
    if len(head)>4096: raise stock.ProtocolError("Неправильный заголовок")
    msg=json.loads(head)
    count=msg.get("byte_count")
    if type(count) is not int or not 9*_BLOCK<=count<=_MAX_PAYLOAD: raise stock.ProtocolError("Неправильный размер")
    payload=sys.stdin.buffer.read(count+1)
    _worker(msg,payload)

def _launch(plan,stop,progress):
    # Parent watchdog bounds each kernel request even when it stalls, kills
    # the disposable child on stop, and never launches a replacement child.
    msg={"fingerprint":plan.fingerprint,"instance":plan.instance,"sha256":plan.sha256,
         "byte_count":plan.byte_count,"nonce":plan._nonce,"parent":os.getpid(),"consent":"replace-stock-media-once"}
    with tempfile.TemporaryFile() as stream:
        stream.write(json.dumps(msg).encode()+b"\n");stream.write(plan.payload);stream.seek(0)
        child=subprocess.Popen([sys.executable,"-I",str(Path(__file__).resolve()),"--worker"],
                   stdin=stream,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,close_fds=True)
        try:
            fd=child.stdout.fileno()
            os.set_blocking(fd,False)
            poll=select.poll();poll.register(fd,select.POLLIN|select.POLLERR|select.POLLHUP)
            pending=b""; sent=0; started=False; done=False
            watchdog=time.monotonic()+_WATCHDOG; overall=time.monotonic()+max(12,plan.blocks*.85+12)
            while True:
                if stop.is_set(): raise stock.Stopped("Передача прервана пользователем")
                if time.monotonic()>min(watchdog,overall): raise stock.ProtocolError("Тайм-аут USB; автоматического повтора нет")
                events=poll.poll(50)
                if events:
                    raw=os.read(fd,4096)
                    if not raw: break
                    pending+=raw
                    if len(pending)>8192:raise stock.ProtocolError("Неожиданно длинный ответ USB-помощника")
                    while b"\n" in pending:
                        line,pending=pending.split(b"\n",1);watchdog=time.monotonic()+_WATCHDOG
                        line=line.decode("utf-8","replace")
                        if line=="START" and not started:
                            started=True
                        elif line.startswith("P ") and started and not done:
                            parts=line.split()
                            if len(parts)!=3 or not all(x.isdigit() for x in parts[1:]):raise stock.ProtocolError("Некорректный прогресс")
                            n,total=map(int,parts[1:])
                            if total!=plan.blocks or n!=sent+1 or n>total:raise stock.ProtocolError("Некорректный порядок блоков")
                            sent=n
                            if progress is not None:progress(sent,total)
                        elif line=="DONE "+plan.sha256 and sent==plan.blocks:
                            done=True
                        else: raise stock.ProtocolError(line[:240] or "Неизвестный ответ помощника")
                elif child.poll() is not None: break
            if child.wait(.25)!=0 or not done or pending:
                raise stock.ProtocolError("Подтверждение завершения не получено")
        finally:
            if child.poll() is None:
                child.kill()
                try:child.wait(.2)
                except subprocess.TimeoutExpired:threading.Thread(target=child.wait,daemon=True).start()
            child.stdout.close()

def upload(plan,*,stop,approved=False,progress=None):
    global _active
    if approved is not True or not isinstance(stop,threading.Event) or stop.is_set() or not isinstance(plan,Plan):
        raise stock.ProtocolError("Требуется явное подтверждение именно этого GIF")
    with _lock:
        if _active: raise stock.ProtocolError("Другой импорт ещё выполняется")
        original=_registry.pop(plan._nonce,None)
        if original is not plan or time.monotonic()>=plan.expires:
            raise stock.ProtocolError("План устарел или уже использован. Выберите изображение снова.")
        if plan.instance in _failed: raise stock.ProtocolError("Сначала переподключите клавиатуру")
        _active=True
    try:
        now=permission_status(plan.fingerprint)
        if now["instance"]!=plan.instance or not (now["config_rw"] and now["data_rw"]):
            raise stock.ProtocolError("USB или права изменились после подтверждения")
        try:
            if stop.is_set(): raise stock.Stopped("Передача отменена до запуска")
            _launch(plan,stop,progress)
        except BaseException:
            with _lock:_failed.add(plan.instance)
            raise
    finally:
        with _lock:_active=False

if __name__=="__main__":
    if sys.argv[1:]!=["--worker"]:sys.exit("Импорт GIF доступен только вручную из интерфейса Studio.")
    try:_child()
    except Exception as e:print("Ошибка: "+str(e),flush=True);sys.exit(1)
