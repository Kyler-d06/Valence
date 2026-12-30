"""External research evidence and upstream parser are not distributed."""
from pathlib import Path
SOURCES=Path(__file__).resolve().parent/"public-sources"
def _held(*args,**kwargs):
    raise ValueError("External research evidence is not admitted")
require_reviewed_parser=evidence=fingerprint=abstract_page=inputs=collect=plan=verify=_held
