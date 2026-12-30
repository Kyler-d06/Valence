"""Network-free public distribution; external snapshots are not bundled."""
from pathlib import Path
FOLDER=Path(__file__).resolve().parent/"var/public"
def update():
    raise ValueError("External feeds are not available in this local-only distribution")
