"""No tests in this module or its helpers access a real USB node."""
import hashlib
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from ak820_stock import stock
from ak820_stock import volatile as v
from test_stock_backend import fixture

class FakeIoctl:
    def __init__(self,status=1,n=65,send_len=65):
        self.data=[]; self.reads=0; self.status=status; self.n=n; self.send_len=send_len
    def __call__(self,fd,op,buf,mutate):
        assert fd==-42 and len(buf)==65
        if op==v._ioc(3,6,65):
            self.data.append(bytes(buf)); return self.send_len
        assert op==v._ioc(3,7,65)
        self.reads+=1
        start=int(self.n==65); buf[start:start+4]=bytes([4,2,0,self.status])
        return self.n

class LiveRGB(unittest.TestCase):
    def setUp(self):
        self.event=threading.Event()
    def _draw(self,io,stop=lambda:None):
        with patch.object(v.time,"sleep"),patch.object(v.fcntl,"ioctl",io):
            v._clocked_frame(-42,{"q":"#12abff"},stop)
    def test_report_transcript(self):
        for n in (64,65):
            fake=FakeIoctl(n=n); self._draw(fake)
            self.assertEqual(fake.reads,1); self.assertEqual(len(fake.data),10)
            self.assertTrue(all(len(p)==65 and p[0]==0 for p in fake.data))
            self.assertEqual(fake.data[0][1:],stock.command(0x20,count=8))
            self.assertEqual(b"".join(d[1:] for d in fake.data[1:-1]),stock.live_frame({"q":"12abff"}))
            self.assertEqual(fake.data[-1][1:],stock.command(2))
    def test_ack_refusal_pending_short(self):
        for fake in (FakeIoctl(status=2),FakeIoctl(n=8),FakeIoctl(send_len=48)):
            with self.assertRaises(stock.ProtocolError): self._draw(fake)
            self.assertLessEqual(fake.reads,8); self.assertLessEqual(len(fake.data),10)
    def test_exact_echo_is_unconfirmed_visual_test_required(self):
        for n in (64,65):
            fake=FakeIoctl(n=n,status=0); self._draw(fake)
            self.assertEqual(len(fake.data),10)
            self.assertEqual(fake.reads,1)
    def test_midframe_stop_prevents_next_report(self):
        fake=FakeIoctl()
        def stop():
            if len(fake.data)==3: raise stock.Stopped("off")
        with self.assertRaises(stock.Stopped): self._draw(fake,stop)
        self.assertEqual(len(fake.data),3); self.assertEqual(fake.reads,0)
    def test_optin_mandatory(self):
        with patch.object(v,"_locate") as lookup,patch.object(v,"_invoke") as send:
            with self.assertRaises(stock.ProtocolError): v.test_frame("x",{},stop=self.event)
            self.event.set()
            with self.assertRaises(stock.ProtocolError): v.test_frame("x",{},stop=self.event,approved=True)
            lookup.assert_not_called(); send.assert_not_called()
    def test_one_test_then_explicit_more(self):
        with patch.object(v,"_locate",return_value=(None,None,None,'1-2/1:4')),patch.object(v,"_invoke") as send:
            grant=v.test_frame('a'*64,{"q":"00ffaa"},stop=self.event,approved=True)
            self.assertEqual(send.call_count,1)
            grant._last-=1; grant.send_frame({"q":"ee8800"})
            self.assertEqual(send.call_count,2)
            grant.close()
            with self.assertRaises(stock.Stopped): grant.send_frame({})
            self.assertEqual(send.call_count,2)
    def test_fail_once_invalidate_grant(self):
        grant=v.RGBGrant('a'*64,'x',self.event); grant._last-=1
        with patch.object(v,"_invoke",side_effect=stock.ProtocolError("disconnect")) as send:
            with self.assertRaises(stock.ProtocolError): grant.send_frame({})
            with self.assertRaises(stock.Stopped): grant.send_frame({})
            self.assertEqual(send.call_count,1)
    def test_lease_expiry_before_child(self):
        grant=v.RGBGrant('a'*64,'x',self.event); grant._end=0
        with patch.object(v,"_invoke") as send:
            with self.assertRaises(stock.Stopped): grant.send_frame({})
            send.assert_not_called()
    def test_busy_does_not_queue(self):
        grant=v.RGBGrant('a'*64,'x',self.event); grant._lock.acquire()
        with patch.object(v,"_invoke") as send:
            with self.assertRaises(stock.ProtocolError): grant.send_frame({})
            send.assert_not_called()
    def test_fd_attestation(self):
        raw=b"mock-vendor-report"; good=hashlib.sha256(raw).hexdigest()
        def ioctl(fd,req,buf,mutate):
            if req==v._ioc(2,3,8): struct.pack_into("=IHH",buf,0,3,0xc45,0x8009)
            elif req==v._ioc(2,1,4): struct.pack_into("=I",buf,0,len(raw))
            elif req==v._ioc(2,2,4100): buf[4:4+len(raw)]=raw
            else: self.fail("Unexpected ioctl")
            return 0
        with patch.object(v.fcntl,"ioctl",side_effect=ioctl):
            v._fd_attest(-42,good)
            with self.assertRaises(stock.ProtocolError): v._fd_attest(-42,'0'*64)
    def test_binds_config_node_to_passive_fingerprint_and_enumeration(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); bus=root/'usb'; bus.mkdir(); devclass=root/'class'; devclass.mkdir()
            it=fixture(bus); (it/'devnum').write_text('4'); (it/'busnum').write_text('1')
            hid=next(it.glob('*:1.3/0003:*')); raw=hid/'hidraw'/'hidraw9'; raw.mkdir(parents=True); (raw/'dev').write_text('250:9')
            c=devclass/'hidraw9'; c.mkdir(); (c/'device').symlink_to(hid.resolve())
            fp=stock.discover(bus)[0].fingerprint
            with patch.object(v,'BUS',bus),patch.object(v,'CLASS',devclass):
                self.assertEqual(v._locate(fp)[1:],('hidraw9','250:9','1-2.3/1:4'))
                with self.assertRaises(stock.ProtocolError): v._locate(fp[:-1]+'X')
                with self.assertRaises(stock.ProtocolError): v._locate('0'*64)
                (c/'device').unlink(); (c/'device').symlink_to(it)
                with self.assertRaises(stock.ProtocolError): v._locate(fp)
    def test_wrong_enumeration_no_rw_open(self):
        with patch.object(v.os,'geteuid',return_value=1000),patch.object(v,'_locate',return_value=(None,None,None,'new')),patch.object(v.os,'open') as op:
            with self.assertRaises(stock.ProtocolError): v._one('a'*64,{},'old',0)
            op.assert_not_called()
    def test_helper_killed_on_cancel(self):
        child=Mock(); child.poll.return_value=None
        def stalled(**kw):
            self.event.set()
            raise subprocess.TimeoutExpired('mock',0.015)
        child.communicate.side_effect=stalled
        with patch.object(v.subprocess,'Popen',return_value=child):
            with self.assertRaises(stock.Stopped): v._invoke('a'*64,{},'instance',self.event)
        child.kill.assert_called_once()
    def test_guarded_helper_starts_without_pythonpath(self):
        args=[sys.executable,'-I',v.__file__,'--worker']
        result=subprocess.run(args,input=b'{}',capture_output=True,timeout=3,cwd='/')
        self.assertEqual(result.returncode,1); self.assertIn('подтверждения',result.stderr.decode())
