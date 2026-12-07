"""Deprecated name of tools/fetch_ortho.py, kept for one version: runs it with the same arguments."""
import runpy
import sys
from pathlib import Path

print("note: tools/fetch_pnoa.py is now tools/fetch_ortho.py (this old name will be removed in the next version)", file=sys.stderr)
sys.path.insert(0, str(Path(__file__).resolve().parent))
runpy.run_path(str(Path(__file__).resolve().parent / "fetch_ortho.py"), run_name="__main__")
