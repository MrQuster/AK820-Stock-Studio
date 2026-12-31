"""Independent installed package checks (Arch only; no physical hardware).
Run as a regular user after a normal pacman install:
  python tests/installed_contract.py
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

class InstalledContract(unittest.TestCase):
    def test_package_manifest(self):
        p=subprocess.run(['pacman','-Qlq','ak820-stock-studio'],text=True,capture_output=True,check=True)
        paths=set('/'+x.lstrip('/') for x in p.stdout.splitlines())
        self.assertIn('/usr/bin/ak820-stock-studio',paths)
        self.assertIn('/usr/bin/ak820-stockctl',paths)
        self.assertIn('/usr/bin/ak820-stock-theme-preview',paths)
        self.assertFalse(any(s.startswith(('/etc/udev/','/usr/lib/udev/','/usr/lib/systemd/','/etc/xdg/autostart/','/usr/lib/modules/')) for s in paths))
        self.assertTrue(any('optional/70-ak820-stock-rgb.rules' in x for x in paths))
        self.assertFalse(any(x.endswith(('.bin','.hex','.uf2')) for x in paths))

    def test_menu_and_capabilities(self):
        desktop=Path('/usr/share/applications/ak820-stock-studio.desktop').read_text()
        self.assertIn('\nExec=ak820-stock-studio\n',desktop)
        info=json.loads(subprocess.check_output(['ak820-stockctl','info'],text=True))
        self.assertFalse(info['physical_writes'])
        self.assertIn('RGB',info['optional_device_write']);self.assertIn('GIF',info['optional_device_write'])
        self.assertIn('no live transport',info['tft'])

    def test_reproducible_mock_no_inputs(self):
        cmd=['ak820-stockctl','simulate-rgb','--color','#55bbdd']
        a,b=(subprocess.check_output(cmd) for _ in range(2))
        self.assertEqual(a,b); data=json.loads(a);self.assertEqual(data['device_writes'],0); self.assertEqual(data['key_count'],81)
        bad=subprocess.run(['ak820-stockctl','simulate-rgb','--color','garbage'],capture_output=True)
        self.assertNotEqual(bad.returncode,0)

    def test_local_only_theme_opt_in(self):
        with tempfile.TemporaryDirectory() as d:
            run=subprocess.run(['ak820-stock-theme-preview','--config',str(Path(d)/'missing.json')],capture_output=True,text=True)
        self.assertNotEqual(run.returncode,0);self.assertIn('staying off',run.stderr)
        docs=Path('/usr/share/doc/ak820-stock-studio')
        example=docs/'theme-examples'/'ak820-theme-preview.service'
        self.assertIn('ExecStart=/usr/bin/ak820-stock-theme-preview',example.read_text())
        self.assertTrue((docs/'theme-examples/palette.json.tmpl').is_file())

    def test_sources_installed_with_licenses_and_docs(self):
        base=Path('/usr/lib/ak820-stock-studio/ak820_stock')
        for n in ('app','stock','ak820_music','editor','volatile','theme','theme_service'):self.assertTrue((base/(n+'.py')).is_file(),n)
        doc=Path('/usr/share/doc/ak820-stock-studio')
        self.assertTrue((doc/'docs/CAPABILITIES.md').is_file())
        self.assertTrue((doc/'docs/THEME.ru.md').is_file())
        self.assertTrue((doc/'evidence/STOCK-EVIDENCE.md').is_file())
        lic=Path('/usr/share/licenses/ak820-stock-studio')
        for n in ('LICENSE','igor-LICENSE.txt','deddroid-MIT.txt'):self.assertTrue((lic/n).is_file(),n)
if __name__=='__main__':unittest.main()
