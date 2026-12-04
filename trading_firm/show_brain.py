"""Print what the firm has learned so far:  python show_brain.py [brain_folder]"""
import json
import sys

from firm.company import Company
from firm.report import print_report

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
cfg = json.load(open("config.json", encoding="utf-8"))
folder = sys.argv[1] if len(sys.argv) > 1 else cfg["brain_dir"]
print_report(Company(cfg, broker=None, brain_dir=folder, verbose=False))
