"""Positive and negative *synthetic* fixtures. Never opens hidraw or physical USB."""
import builtins
from datetime import datetime
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from ak820_stock import stock as s

# Minimal standard top-level application with unnumbered main items.
def report(page,usage,input_size,output_size=0,feature_size=0,numbered=False):
    data=bytes([6,page&255,page>>8,9,usage,0xa1,1,0x75,8])
    if numbered: data+=b'\x85\x01'
    for tag,size in ((0x81,input_size),(0x91,output_size),(0xb1,feature_size)):
        if size: data+=bytes([0x96])+size.to_bytes(2,"little")+bytes([tag,2])
    return data+b'\xc0'

def fixture(root,port="1-2.3",vid=s.VID,pid=s.PID,version=s.BCD,interfaces=None,config_mod=None):
    if interfaces is None:
        interfaces={0:report(1,6,8),1:report(0xc,1,2,numbered=True),
                    2:report(0xff68,0x61,64,4096),3:report(0xff13,1,64,64,64)}
    item=root/port; item.mkdir()
    attrs={"idVendor":vid,"idProduct":pid,"bcdDevice":version,"bNumInterfaces":"4","product":"AK820"}
    for k,v in attrs.items(): (item/k).write_text(v+'\n')
    device=bytearray.fromhex("12 01 00 02 00 00 00 40 45 0c 09 80 14 01 01 02 00 01")
    cfg=bytearray.fromhex("09 02 00 00 04 01 00 80 32")
    for n,r in interfaces.items():
        iface=item/(port+":1."+str(n)); iface.mkdir()
        (iface/"bInterfaceClass").write_text("03")
        (iface/"bInterfaceNumber").write_text(f"{n:02x}")
        hid=iface/f"0003:0C45:8009.{0xA4+n:04X}"; hid.mkdir()
        (hid/"report_descriptor").write_bytes(r)
        cfg+=bytes([9,4,n,0,0,3,0,0,0,9,0x21,0x11,1,0,1,0x22])+len(r).to_bytes(2,"little")
    cfg[2:4]=len(cfg).to_bytes(2,"little")
    if config_mod: config_mod(cfg)
    (item/"descriptors").write_bytes(device+cfg)
    return item

class PassiveIdentity(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory(); self.addCleanup(self.t.cleanup); self.root=Path(self.t.name)
    def test_absent(self):
        self.assertEqual(s.diagnose(self.root/'missing')['status'],'absent')
    def test_passive_and_no_hidraw_dependency(self):
        fixture(self.root)
        result=s.diagnose(self.root)
        self.assertEqual(result['status'],'descriptor-candidate')
        self.assertFalse(result['device_writes']); self.assertIsNone(result['battery_percent'])
        row=result['ports'][0]
        self.assertFalse(row['capture_matches']); self.assertEqual(len(row['hid_report_sha256']),4)
        self.assertTrue(all(len(x)==64 for x in row['hid_report_sha256']))
        self.assertEqual(s.diagnose(self.root),result)
    def test_multiple_matches(self):
        fixture(self.root); fixture(self.root,'2-1')
        self.assertEqual(s.diagnose(self.root)['status'],'ambiguous')
    def test_all_four_interfaces_exact_digest_required(self):
        it=fixture(self.root)
        e=s.discover(self.root)[0]
        with patch.object(s,'CAPTURE_HID_SHA256',e.report_sha256), patch.object(s,'CAPTURE_USB_SHA256',e.descriptor_sha256):
            self.assertEqual(s.diagnose(self.root)['status'],'capture-match')
            f=next(it.glob('*:1.1/*/report_descriptor')); x=bytearray(f.read_bytes()); x[4]=2
            f.write_bytes(x)
            self.assertFalse(s.discover(self.root)[0].capture_matches)
    def test_other_ids_and_firmware(self):
        for i,(k,v) in enumerate((("vid","320f"),("pid","800a"),("pid","fdfd"),("version","0113"))):
            fixture(self.root,f'4-{i+1}',**{k:v})
        self.assertEqual(s.discover(self.root),[])
    def test_reject_wrong_interface(self):
        fixture(self.root,interfaces={0:report(1,6,8),1:report(0xc,1,2),2:report(0xff13,1,64,64,64),3:report(0xff68,0x61,64,4096)})
        self.assertEqual(s.discover(self.root),[])
    def test_reject_wrong_config(self):
        fixture(self.root,config_mod=lambda cfg:cfg.__setitem__(9,250))
        self.assertEqual(s.discover(self.root),[])
    def test_reject_altered_raw_length(self):
        it=fixture(self.root); node=next(it.glob('*:1.3/*/report_descriptor')); node.write_bytes(node.read_bytes()+b'\x00')
        self.assertEqual(s.discover(self.root),[])
    def test_missing_extra_and_duplicate(self):
        for i,number in enumerate((3,5)):
            fixture(self.root,f'3-{i+1}',interfaces={j:report(1,6,8) for j in range(number)})
        it=fixture(self.root,'3-3'); ref=next(it.glob('*:1.3/0003*'))
        (ref.parent/'0003:0C45:8009.0010').mkdir()
        self.assertEqual(s.discover(self.root),[])
    def test_vendor_shape(self):
        invalid=[report(0xff13,1,64,64,65), report(0xff13,1,64,64,64,True),
                 report(0xff67,1,64,64,64),report(0xff13,1,64,64,64)*2,b'\xfc\x00',b'\xc0']
        for i,r in enumerate(invalid):
            fixture(self.root,f'4-{i+1}',interfaces={0:report(1,6,8),1:report(0xc,1,2),2:report(0xff68,0x61,64,4096),3:r})
        self.assertEqual(s.discover(self.root),[])
    def test_cross_port_isolation(self):
        for i,missing in enumerate((2,3)):
            it=fixture(self.root,f'5-{i+1}'); h=next(it.glob(f'*:1.{missing}/*/report_descriptor')); h.unlink()
        self.assertEqual(s.discover(self.root),[])
    def test_device_and_metadata_must_agree(self):
        it=fixture(self.root); fp=it/'descriptors'; data=bytearray(fp.read_bytes()); data[12]=0x15
        fp.write_bytes(data)
        self.assertEqual(s.discover(self.root),[])

class MockBackend(unittest.TestCase):
    def test_no_hardware_adapter(self):
        self.assertFalse(hasattr(s,'Physical')); self.assertFalse(s.capabilities()['physical_writes'])
        with self.assertRaises(s.ProtocolError): s.Engine(object())
    def test_rgb_encoding_and_offsets(self):
        self.assertEqual(len(s.KEYS),81); self.assertEqual(len(set(s.KEYS.values())),81)
        with self.assertRaises(ValueError): s.live_frame({"foo":"#000000"})
        frame=s.live_frame({'w':'#123456'})
        self.assertEqual(len(frame),512)
        for i,(key,num) in enumerate(s.ROWS):
            self.assertEqual(frame[i*4:i*4+4],bytes([num])+ (bytes.fromhex('123456') if key=='w' else bytes(3)))
        self.assertEqual(frame[324:],bytes(188))
    def test_invalid_colors(self):
        for bad in ('12 4 6','ZZ0000','#def',' #112233',[True,0,0],[0,1,-1]):
            with self.assertRaises(ValueError): s.rgb(bad)
    def test_live_reports(self):
        m=s.Mock(); s.Engine(m).live({'q':'2dd4bf'})
        f=[p for k,p in m.log if k=='feature']
        self.assertEqual(len(f),10); self.assertEqual(f[0],s.command(0x20,count=8))
        self.assertEqual(b''.join(f[1:-1]),s.live_frame({'q':'2dd4bf'})); self.assertEqual(f[-1],s.command(2))
        self.assertEqual([p for k,p in m.log if k=='ack'],[0x20,2]); self.assertEqual(m.sent,10)
    def test_invalid_color_doesnt_start_transaction(self):
        m=s.Mock(); e=s.Engine(m)
        with self.assertRaises(ValueError): e.live({'q':'bad'})
        self.assertEqual(m.sent,0); e.live({}); self.assertEqual(m.sent,10)
    def test_explicit_stop_and_aborted_link_no_retry(self):
        stop=threading.Event(); stop.set(); m=s.Mock(); e=s.Engine(m,stop)
        with self.assertRaises(s.Stopped): e.live({})
        self.assertEqual(m.log,[])
        m=s.Mock(fail_at=2); e=s.Engine(m)
        with self.assertRaises(s.ProtocolError): e.live({})
        self.assertEqual(m.sent,2)
        with self.assertRaises(s.Stopped): e.live({})
        self.assertEqual(m.sent,2)
    def test_bad_ack_and_closed_link(self):
        m=s.Mock(); e=s.Engine(m)
        with patch.object(m,'ack',return_value=bytes(64)):
            with self.assertRaises(s.ProtocolError): e.live({})
        self.assertEqual(m.sent,1); self.assertTrue(e.failed)
        m=s.Mock(); m.close()
        with self.assertRaises(s.ProtocolError): s.Engine(m).live({})
    def test_forbidden_command_envelopes(self):
        for args in ((0xf0,), (0x19,), (0x72,1,9), (0x72,3,8),(0x20,0,9),(0x02,1,0),(0x42,), (True,)):
            with self.assertRaises((ValueError,s.ProtocolError)): s.command(*args)
    def test_clock_golden_vector(self):
        m=s.Mock(); s.Engine(m).clock(datetime(2026,10,29,20,40,26)); pp=[p for k,p in m.log if k=='feature']
        self.assertEqual(pp[2][:11], bytes.fromhex("00 01 5a 1a 0a 1d 14 28 1a 00 04"))
        self.assertEqual(pp[2][-2:],b'\xaa\x55'); self.assertEqual(pp[-1],s.command(2))
    def test_remap_local_draft(self):
        p=s.remap_table({"a":[2,1,5,0]}); self.assertEqual(p[56*4:57*4],bytes([2,1,5,0]))
        self.assertEqual(p[-2:],b'\xaa\x55')
        for k,fn in (('fn',False),('esc',True),('backslash',True)):
            with self.assertRaises(ValueError): s.remap_table({k:[2,0,4,0]},fn)
    def test_screen_local_vector(self):
        from PIL import Image
        a=Image.new('RGB',(128,128),'red'); b=Image.new('RGB',(128,128),'blue')
        p=s.encode_screen([a,b],[20,100]); self.assertEqual(len(p),17*4096)
        self.assertEqual(p[:4],b'\x02\x0a\x32\xff')
        self.assertEqual(p[256:260],b'\x00\xf8'*2); self.assertEqual(p[33024:33028],b'\x1f\x00'*2)
        m=s.Mock(); s.Engine(m).screen_simulate(p)
        self.assertEqual(len([1 for k,_ in m.log if k=='output']),17)
        self.assertEqual(m.sent,20); self.assertEqual([v for k,v in m.log if k=='ack'],[0x18,0x72,2])
        for bad in (p[:-1],p[:-1]+b'\x00',bytes([3])+p[1:],p[:1]+b'\x00'+p[2:]):
            with self.assertRaises(ValueError): s.Engine(m).screen_simulate(bad)
    def test_oversize_generator_rejected_without_exhaustion(self):
        import itertools
        with self.assertRaises(ValueError): s.encode_screen(itertools.repeat(None),itertools.repeat(20))
    def test_bad_dimensions_and_delay(self):
        from PIL import Image
        for dim,delay in (((1,1),2),((128,128),511),((128,128),True),((128,128),1)):
            with self.assertRaises(ValueError): s.encode_screen([Image.new("RGB",dim)],[delay])
