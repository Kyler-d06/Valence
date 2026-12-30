"""Public CPU-only distribution: model calibration and private receipts are not bundled."""
import hashlib,os,stat
from pathlib import Path

def _held(*args,**kwargs):
    raise ValueError("Local model resource qualification is not admitted")

pinned=checkpoint=verify_fallback_checkpoint=verify_fallback_runtime=limits=_held

def verify_content(path,pin,size):
    """Streaming hash with stable file identity before/after (not a snapshot).

    Windows path-stat and handle-stat may differ by sub-millisecond creation
    timestamps for the same file. Compare common identity across APIs; within
    each API independently require all identity/time fields to remain stable.
    """
    def common(st):
        return st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns
    def full(st):
        return common(st)+(st.st_ctime_ns,)
    def path_stat():
        if (path.resolve()!=path or path.is_symlink() or path.is_junction()
                or getattr(path.lstat(),"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0)
                or not path.is_file()):
            raise ValueError("Checkpoint path or reparse point changed")
        return path.stat()
    try:
        before=path_stat()
        if before.st_size!=size:
            raise ValueError("Checkpoint changed before verification")
        with path.open("rb") as stream:
            handle_before=os.fstat(stream.fileno())
            if common(handle_before)!=common(before):
                raise ValueError("Checkpoint identity changed")
            actual=hashlib.file_digest(stream,"sha256").hexdigest()
            handle_after=os.fstat(stream.fileno())
            if full(handle_after)!=full(handle_before):
                raise ValueError("Checkpoint changed during verification")
        after=path_stat()
        if full(after)!=full(before) or common(after)!=common(handle_after) or actual!=pin:
            raise ValueError("Checkpoint content pin mismatch")
    except OSError as exc:
        raise ValueError("Checkpoint verification unavailable") from exc

