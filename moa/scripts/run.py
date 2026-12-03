#!/usr/bin/env python3
"""Portable default launch; explicitly opting into native fonts remains possible."""
import os,runpy,sys
from pathlib import Path
root=Path(__file__).resolve().parents[1]
os.environ.setdefault('MOA_FONT_MODE','portable')
sys.path.insert(0,str(root))
runpy.run_path(str(root/'server.py'),run_name='__main__')
