#!/usr/bin/python3 -I
"""Signed-in desktop user's launcher; installed Python path is relative to this file."""
import os
import sys
from pathlib import Path

if os.getuid() != os.geteuid():
    raise SystemExit("Do not run with elevated privileges.")
root = Path(__file__).resolve().parents[1] / "lib" / "ak820-stock-studio"
sys.path.insert(0, str(root))
if Path(__file__).name == "ak820-stockctl":
    from ak820_stock.stock import _main
    _main()
elif Path(__file__).name == "ak820-stock-theme-preview":
    from ak820_stock.theme_service import main
    raise SystemExit(main())
else:
    from ak820_stock.app import main
    raise SystemExit(main())
