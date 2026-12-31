"""Opt-in, single-purpose live RGB feature transaction, for wired stock 0114 only.

No transport exposing arbitrary bytes. No F0/save, RTC, LCD, keymap, output/boot
commands, input event stream, automatic configuration or automatic retry.
Default settings, discovery and mock workflows never start this code.
"""
import fcntl
import errno
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import stat
import struct
import subprocess
import sys
import threading
import time
if __package__:
    from . import stock
else:
    # Launched by an installed, isolated (-I) Python without trusting the
    # caller's cwd/PYTHONPATH; resolve only the enclosing distribution.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from ak820_stock import stock

BUS = Path("/sys/bus/usb/devices")
CLASS = Path("/sys/class/hidraw")
DEV = Path("/dev")
IF3 = 3
_LIMIT = 2.0
_MAX_HZ = 8
_GRANT_SECONDS = 20*60

def _locate(fingerprint):
    if not isinstance(fingerprint,str) or not re.fullmatch(r"[a-f0-9]{64}",fingerprint):
        raise stock.ProtocolError("Требуется полный отпечаток из пассивной проверки USB")
    found=stock.discover(BUS)
    if len(found)!=1 or found[0].fingerprint!=fingerprint:
        raise stock.ProtocolError("Подключите только выбранную AK820 Pro по USB и повторите пассивную проверку")
    e=found[0]; usb=BUS/e.port; iface=usb/(e.port+":1.3")
    hids=[h for h in iface.iterdir() if re.fullmatch(r"0003:0C45:8009\.[0-9A-F]+",h.name.upper())]
    if len(hids)!=1: raise stock.ProtocolError("Неоднозначный управляющий интерфейс")
    hid=hids[0]
    raws=[r for r in (hid/"hidraw").iterdir() if re.fullmatch(r"hidraw[0-9]+",r.name)]
    if len(raws)!=1: raise stock.ProtocolError("Нет единственного узла hidraw для IF3")
    raw=raws[0]
    if (CLASS/raw.name/"device").resolve(strict=True)!=hid.resolve(strict=True):
        raise stock.ProtocolError("Путь USB-интерфейса изменился")
    major_minor=stock._attr(raw,"dev")
    if not re.fullmatch(r"\d+:\d+",major_minor): raise stock.ProtocolError("Некорректный номер hidraw")
    devnum=stock._attr(usb,"devnum"); busnum=stock._attr(usb,"busnum")
    if not re.fullmatch(r"\d{1,3}",devnum) or not re.fullmatch(r"\d{1,3}",busnum):
        raise stock.ProtocolError("Некорректный номер USB")
    return e,raw.name,major_minor, f"{e.port}/{busnum}:{devnum}"

def _ioc(direction,number,size):
    # asm-generic ioctl layout used on Linux x86_64, the supported Arch build.
    return (direction<<30)|(size<<16)|(ord('H')<<8)|number

def _fd_attest(fd, expected_report):
    info=bytearray(8)
    fcntl.ioctl(fd,_ioc(2,3,8),info,True)
    if struct.unpack("=IHH",info)!=(3,0x0c45,0x8009):
        raise stock.ProtocolError("Открыт не тот USB-контроллер")
    size=bytearray(4); fcntl.ioctl(fd,_ioc(2,1,4),size,True)
    n=struct.unpack("=I",size)[0]
    if not 1<=n<=4096: raise stock.ProtocolError("Некорректный дескриптор hidraw")
    desc=bytearray(4100); struct.pack_into("=I",desc,0,n)
    fcntl.ioctl(fd,_ioc(2,2,4100),desc,True)
    if struct.unpack_from("=I",desc)[0]!=n or hashlib.sha256(desc[4:n+4]).hexdigest()!=expected_report:
        raise stock.ProtocolError("Дескриптор открытого IF3 изменился")

def _clocked_frame(fd, colors, keep_going):
    # deddroid/ak820-rs@649b8bc...::Device::live_frame: SET 20/8, 8 data
    # SETs, SET 02 (end transaction, NOT F0/save), GET final status. The only
    # variable data are validated RGB bytes in the fixed 81-key index layout.
    packets=stock.chunks(stock.live_frame(colors))
    assert len(packets)==8 and all(len(p)==64 for p in packets)
    commands=[(stock.command(0x20,count=8),.005),*((p,.002) for p in packets),(stock.command(0x02),.005)]
    for payload,delay in commands:
        time.sleep(delay); keep_going()
        buf=bytearray(b"\x00"+payload)
        if fcntl.ioctl(fd,_ioc(3,6,65),buf,True)!=65:
            raise stock.ProtocolError("Неполная передача, повтор отключён")
    # Some implementations discard this acknowledgement. We fail closed rather
    # than continue a session if the firmware did not confirm transaction end.
    # Two kernel presentations exist: unnumbered payload or zero report prefix.
    for _ in range(8):
        time.sleep(.012); keep_going()
        reply=bytearray(65)
        n=fcntl.ioctl(fd,_ioc(3,7,65),reply,True)
        if n not in (64,65): raise stock.ProtocolError("Неполный ответ AK820")
        b=reply[1:] if n==65 and reply[0]==0 else reply[:n]
        if b[:2]!=b"\x04\x02" or b[3]==0: continue
        if b[3]!=1: raise stock.ProtocolError("Клавиатура отклонила тест RGB")
        return
    raise stock.ProtocolError("Нет подтверждения RGB, новые кадры заблокированы")

def _one(fingerprint, colors, expected_instance, parent):
    if not sys.platform.startswith("linux") or platform.machine().lower() not in ("x86_64","amd64"):
        raise stock.ProtocolError("Доступно только в Arch Linux x86_64")
    if os.geteuid()==0: raise stock.ProtocolError("Не запускайте Studio с sudo")
    if not isinstance(colors,dict) or len(colors)>81: raise stock.ProtocolError("Некорректная палитра")
    stock.live_frame(colors) # validate all data before opening the node
    e,name,major_minor,instance=_locate(fingerprint)
    if instance!=expected_instance: raise stock.ProtocolError("Клавиатура была переподключена")
    check=time.monotonic()+_LIMIT
    def guard():
        if os.getppid()!=parent or time.monotonic()>=check: raise stock.Stopped("RGB-сеанс отменён")
    guard()
    fd=os.open(DEV/name,os.O_RDWR|os.O_NONBLOCK|os.O_CLOEXEC|os.O_NOFOLLOW)
    try:
        st=os.fstat(fd)
        if not stat.S_ISCHR(st.st_mode) or f"{os.major(st.st_rdev)}:{os.minor(st.st_rdev)}"!=major_minor:
            raise stock.ProtocolError("Номер hidraw не совпал")
        # Cooperating Studio clients cannot overlap. Other vendor apps must be
        # closed; Linux flock is advisory and cannot exclude arbitrary clients.
        try: fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EWOULDBLOCK,errno.EAGAIN):
                raise stock.ProtocolError("Закройте другие программы управления клавиатурой") from exc
            raise
        _fd_attest(fd,e.report_sha256[IF3])
        if _locate(fingerprint)!=(e,name,major_minor,instance):
            raise stock.ProtocolError("Устройство сменилось до начала теста")
        _clocked_frame(fd,colors,guard)
    finally: os.close(fd)
    return instance

def _child():
    raw=sys.stdin.buffer.read(8193)
    if len(raw)>8192: raise stock.ProtocolError("Слишком много данных")
    msg=json.loads(raw)
    if set(msg)!={"fingerprint","colors","instance","consent","parent"} or msg["consent"]!="once-volatile-rgb" or msg["parent"]!=os.getppid():
        raise stock.ProtocolError("Нет явного подтверждения локального сеанса")
    print(_one(msg["fingerprint"],msg["colors"],msg["instance"],msg["parent"]))

def _invoke(fingerprint,colors,instance,stop):
    """One disposable helper. No queued frames or multiple ioctl retries."""
    if stop.is_set(): raise stock.Stopped("Сеанс остановлен")
    safe={k:stock.rgb(v).hex() for k,v in colors.items()}
    stock.live_frame(safe)
    payload=json.dumps({"fingerprint":fingerprint,"colors":safe,"instance":instance,
                        "consent":"once-volatile-rgb","parent":os.getpid()}).encode()
    child=subprocess.Popen([sys.executable,"-I",str(Path(__file__).resolve()),"--worker"],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,close_fds=True)
    until=time.monotonic()+_LIMIT
    try:
        while True:
            if stop.is_set(): raise stock.Stopped("Сеанс остановлен")
            if time.monotonic()>=until: raise stock.ProtocolError("Время ожидания USB истекло; без повторов")
            try:
                out,err=child.communicate(input=payload,timeout=.015); break
            except subprocess.TimeoutExpired: payload=None
        if child.returncode:
            raise stock.ProtocolError(err.decode("utf-8","replace").strip()[:220] or "Ошибка USB")
        if out.decode("ascii").strip()!=instance: raise stock.ProtocolError("Не подтверждён выбранный USB-порт")
    finally:
        if child.poll() is None:
            child.kill()
            try: child.wait(.15)
            except subprocess.TimeoutExpired:
                # A kernel ioctl may finish later; SIGKILL remains pending.
                threading.Thread(target=child.wait,daemon=True).start()
        for pipe in (child.stdin,child.stdout,child.stderr):
            if pipe is not None: pipe.close()

class RGBGrant:
    """After an observed one-frame test only. No saving of permission to disk."""
    def __init__(self,fingerprint,instance,stop):
        self.fingerprint=fingerprint; self.instance=instance; self.stop=stop
        self._end=time.monotonic()+_GRANT_SECONDS; self._last=time.monotonic()
        self._lock=threading.Lock(); self._closed=False
    def close(self):
        self.stop.set(); self._closed=True
    def send_frame(self,colors):
        if not self._lock.acquire(False): raise stock.ProtocolError("Предыдущий кадр ещё передаётся")
        try:
            if self._closed or self.stop.is_set(): raise stock.Stopped("Сеанс завершён")
            if time.monotonic()>=self._end: raise stock.Stopped("Истекли 20 минут; подтвердите новый сеанс")
            delay=1/_MAX_HZ-(time.monotonic()-self._last)
            if delay>0 and self.stop.wait(delay): raise stock.Stopped("Сеанс завершён")
            _invoke(self.fingerprint,colors,self.instance,self.stop); self._last=time.monotonic()
        except BaseException:
            self.close(); raise
        finally: self._lock.release()

def test_frame(fingerprint,colors,*,stop,approved=False):
    """Click-to-test. Fingerprint must come from *this* attached device's passive
    report shown to the owner. Explicit physical board confirmation required:
    USB capture similarity alone cannot establish board identity.
    """
    if approved is not True or not isinstance(stop,threading.Event) or stop.is_set():
        raise stock.ProtocolError("Нужно отдельное согласие на тест одного временного кадра")
    _,_,_,instance=_locate(fingerprint)
    _invoke(fingerprint,colors,instance,stop)
    return RGBGrant(fingerprint,instance,stop)

if __name__=="__main__":
    if sys.argv[1:]!=["--worker"]:
        print("Временный RGB включается отдельно в AK820 Studio после пассивной проверки USB.")
    else:
        try: _child()
        except Exception as exc:
            print(str(exc),file=sys.stderr); sys.exit(1)
