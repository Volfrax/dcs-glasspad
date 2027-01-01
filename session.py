"""File verification and process inventory for the companion."""
from pathlib import Path
import hashlib, os, subprocess, csv, io
def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def running():
    out=subprocess.check_output([str(Path(os.environ['SystemRoot'])/'System32/tasklist.exe'),'/fo','csv','/nh'],creationflags=subprocess.CREATE_NO_WINDOW,timeout=12)
    rows=list(csv.reader(io.StringIO(out.decode('ascii','replace'))))
    if not any(r and r[0].lower()=='tasklist.exe' for r in rows):raise RuntimeError('status unavailable')
    return [int(r[1]) for r in rows if len(r)>1 and r[0].lower() in ('dcs.exe','dcs_updater.exe')]
