"""Stock LCD transport tests: synthetic device, no physical USB."""
from dataclasses import replace
import hashlib
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch,Mock
from ak820_stock import stock
from ak820_stock import manual_media as m
from ak820_stock import volatile
from test_stock_backend import fixture
from PIL import Image

def picture(n=1):
    return stock.encode_screen([Image.new("RGB",(128,128),"#22aabb")]*n,[20]*n)

class Media(unittest.TestCase):
    def setUp(self):
        m._registry.clear();m._failed.clear();m._active=False
        self.event=threading.Event()
        self.info={"instance":"1-2/1:4","config_rw":True,"data_rw":True}
        self.lookup=self.enterContext(patch.object(m,"permission_status",return_value=self.info))
    def test_payload_exact_hash_and_header(self):
        raw=picture(2); plan=m.prepare("a"*64,raw)
        self.assertEqual(plan.frames,2);self.assertEqual(plan.blocks,17)
        self.assertEqual(plan.byte_count,len(raw));self.assertEqual(plan.sha256,hashlib.sha256(plan.payload).hexdigest())
        self.assertEqual(plan.payload[:-3840],raw[:-3840]);self.assertEqual(plan.payload[-3840:],bytes(3840))
    def test_malformed_inputs_no_lookup(self):
        p=picture()
        for bad in (None, b"",p[:-1], bytes([3])+p[1:],p[:1]+b"\0"+p[2:],p[:-1]+b"\xaa"):
            with self.assertRaises(ValueError):m.prepare("a"*64,bad)
        self.lookup.assert_not_called()
    def test_permission_declined(self):
        self.info["data_rw"]=False
        with self.assertRaises(stock.ProtocolError):m.prepare("a"*64,picture())
    def test_exact_plan_and_confirm_once(self):
        plan=m.prepare("a"*64,picture())
        with patch.object(m,"_launch") as launch:
            with self.assertRaises(stock.ProtocolError):m.upload(plan,stop=self.event)
            with self.assertRaises(stock.ProtocolError):m.upload(replace(plan,_nonce="forged"),stop=self.event,approved=True)
            launch.assert_not_called()
            m.upload(plan,stop=self.event,approved=True)
            launch.assert_called_once()
            with self.assertRaises(stock.ProtocolError):m.upload(plan,stop=self.event,approved=True)
            launch.assert_called_once()
    def test_equal_plan_copy_is_not_consent(self):
        p=m.prepare("a"*64,picture())
        copy=replace(p)
        with patch.object(m,"_launch") as launch:
            with self.assertRaises(stock.ProtocolError):m.upload(copy,stop=self.event,approved=True)
            launch.assert_not_called()
    def test_pin_changed_before_launch(self):
        p=m.prepare("a"*64,picture())
        self.info["instance"]="1-2/1:5"
        with patch.object(m,"_launch") as launch:
            with self.assertRaises(stock.ProtocolError):m.upload(p,stop=self.event,approved=True)
            launch.assert_not_called()
    def test_expired_plan(self):
        p=m.prepare("a"*64,picture())
        with patch.object(m.time,"monotonic",return_value=p.expires+1),patch.object(m,"_launch") as launch:
            with self.assertRaises(stock.ProtocolError):m.upload(p,stop=self.event,approved=True)
            launch.assert_not_called()
    def test_failure_needs_reconnect_no_retry(self):
        plan=m.prepare("a"*64,picture())
        with patch.object(m,"_launch",side_effect=OSError("USB disconnected")) as launch:
            with self.assertRaises(OSError):m.upload(plan,stop=self.event,approved=True)
            with self.assertRaises(stock.ProtocolError):m.prepare("a"*64,picture())
            launch.assert_called_once()
        self.info["instance"]="2-4/1:7"
        self.assertEqual(m.prepare("a"*64,picture()).instance,self.info["instance"])
    def test_prior_plan_invalidated_by_new_review(self):
        a=m.prepare("a"*64,picture());b=m.prepare("a"*64,picture(2))
        with patch.object(m,"_launch") as launch:
            with self.assertRaises(stock.ProtocolError):m.upload(a,stop=self.event,approved=True)
            m.upload(b,stop=self.event,approved=True)
            self.assertEqual(launch.call_count,1)
    def test_busy_refused(self):
        m._active=True
        with self.assertRaises(stock.ProtocolError):m.prepare("a"*64,picture())
    def test_approved_stop_no_io(self):
        p=m.prepare("a"*64,picture());self.event.set()
        with patch.object(m,"_launch") as launch:
            with self.assertRaises(stock.ProtocolError):m.upload(p,stop=self.event,approved=True)
            launch.assert_not_called()

class Transcript(unittest.TestCase):
    def setUp(self):
        self.log=[];self.p=m._validated(picture(2)); self.progress=[]
    def write(self,fd,packet):
        self.assertEqual(fd,-2);self.assertEqual(len(packet),4097)
        self.log.append(("OUTPUT",packet));return 4097
    def feature(self,fd,packet):
        self.assertEqual(fd,-3);self.log.append(("FEATURE",packet))
    def ack(self,fd,command,guard):
        self.log.append(("ACK",command[1]))
    def data_ack(self,fd,guard):
        self.log.append(("DATA_ACK",fd))
    def run_protocol(self,**extras):
        with patch.object(m,"_set_feature",self.feature),patch.object(m,"_feature_ack",self.ack),patch.object(m.os,"write",extras.get("write",self.write)),patch.object(m,"_data_ack",extras.get("data_ack",self.data_ack)),patch.object(m.time,"sleep"):
            m._transfer(-3,-2,self.p,extras.get("guard",lambda:None),lambda a,b:self.progress.append((a,b)))
    def test_exact_v114_sequence(self):
        self.run_protocol()
        feature=[p for kind,p in self.log if kind=="FEATURE"]
        self.assertEqual(len(feature),4);self.assertEqual([p[1] for p in feature],[0x18,0x72,0x02,0xf0])
        self.assertEqual(feature[1][:10],bytes.fromhex("04 72 01 00 00 00 00 00 11 00"))
        blocks=[p for k,p in self.log if k=="OUTPUT"]
        self.assertEqual(len(blocks),17);self.assertTrue(all(p[0]==0 for p in blocks))
        self.assertEqual(b"".join(p[1:] for p in blocks),self.p)
        self.assertEqual(self.progress,[(n,17) for n in range(1,18)])
        self.assertEqual(len([p for k,p in self.log if k=="DATA_ACK"]),17)
    def test_bad_output_prevents_commit_and_finish(self):
        with self.assertRaises(stock.ProtocolError):self.run_protocol(write=lambda *a:4096)
        self.assertEqual([p[1] for k,p in self.log if k=="FEATURE"],[0x18,0x72])
        self.assertEqual(self.progress,[])
    def test_real_io_error_aborts_without_retry(self):
        def bad(*a):raise stock.ProtocolError("timeout")
        with self.assertRaises(stock.ProtocolError):self.run_protocol(data_ack=bad)
        self.assertEqual(len([p for k,p in self.log if k=="OUTPUT"]),1)
        self.assertEqual(self.progress,[])
    def test_cancellation_stops_next_block(self):
        def guard():
            if len(self.progress)>=3:raise stock.Stopped("cancel")
        with self.assertRaises(stock.Stopped):self.run_protocol(guard=guard)
        self.assertEqual(len([p for k,p in self.log if k=="OUTPUT"]),3)
        self.assertEqual([p[1] for k,p in self.log if k=="FEATURE"],[0x18,0x72])
    def test_forbidden_op_and_count(self):
        for args in ((0x20,), (0x28,), (0x72,3,9), (0x72,1,8), (0x72,1,1129), (0xf0,1)):
            with self.assertRaises(stock.ProtocolError):m._command_packet(*args)
    def test_ack_channel_no_feature_read(self):
        class Poll:
            def register(self,*args):pass
            def poll(self,*args):return [(-2,m.select.POLLIN)]
        with patch.object(m.select,"poll",return_value=Poll()),patch.object(m.os,"read",return_value=b"\x01\x5a\x02"+bytes(61)) as rd,patch.object(m.fcntl,"ioctl") as ioctl:
            m._data_ack(-2,lambda:None);rd.assert_called_once_with(-2,64);ioctl.assert_not_called()
        with patch.object(m.select,"poll",return_value=Poll()),patch.object(m.os,"read",return_value=b"\x01\x5a\x02"):
            self.assertTrue(m._data_ack(-2,lambda:None))
        for data in (b"",b"abc"):
            with patch.object(m.select,"poll",return_value=Poll()),patch.object(m.os,"read",return_value=data):
                with self.assertRaises(stock.ProtocolError):m._data_ack(-2,lambda:None)
        with patch.object(m.select,"poll",return_value=Poll()),patch.object(m.os,"read",return_value=bytes(64)):
            self.assertFalse(m._data_ack(-2,lambda:None))
        class Absent:
            def register(self,*args):pass
            def poll(self,*args):return []
        with patch.object(m.select,"poll",return_value=Absent()),patch.object(m.os,"read") as rd:
            self.assertFalse(m._data_ack(-2,lambda:None));rd.assert_not_called()
    def test_control_status_rejection_or_short(self):
        def fake(status,n):
            def ioctl(fd,cmd,buf,mut):
                buf[:5]=bytes([0,4,0x18,0,status]);return n
            return ioctl
        for status,n in ((1,65),(2,65),(0,65),(1,10)):
            with patch.object(m.fcntl,"ioctl",fake(status,n)),patch.object(m.time,"sleep"):
                if status in (0,1) and n==65:m._feature_ack(4,m._command_packet(0x18),lambda:None)
                else:
                    with self.assertRaises(stock.ProtocolError):m._feature_ack(4,m._command_packet(0x18),lambda:None)

class NodeLock(unittest.TestCase):
    def test_distinct_paths_same_device_ancestor(self):
        with tempfile.TemporaryDirectory() as td:
            t=Path(td);bus=t/'usb';bus.mkdir();klass=t/'class';klass.mkdir()
            it=fixture(bus);(it/'devnum').write_text('4');(it/'busnum').write_text('1')
            for idx,num in ((3,8),(2,7)):
                hid=next(it.glob(f'*:1.{idx}/0003:*'));raw=hid/'hidraw'/f'hidraw{num}';raw.mkdir(parents=True)
                (raw/'dev').write_text(f'250:{num}');c=klass/f'hidraw{num}';c.mkdir();(c/'device').symlink_to(hid.resolve())
            fp=stock.discover(bus)[0].fingerprint
            with patch.object(volatile,"BUS",bus),patch.object(volatile,"CLASS",klass):
                cfg,disp=m._locate(fp)
                self.assertEqual(cfg[1:3],("hidraw8","250:8"));self.assertEqual(disp[1:3],("hidraw7","250:7"));self.assertEqual(cfg[3],disp[3])
                (klass/'hidraw7'/'device').unlink();(klass/'hidraw7'/'device').symlink_to(it)
                with self.assertRaises(stock.ProtocolError):m._locate(fp)
if __name__=="__main__":unittest.main()
