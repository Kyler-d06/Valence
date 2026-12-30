"""Windows-only, no-replace publication by handle within the trusted ledger."""
from contextlib import contextmanager,ExitStack
import ctypes as c
from ctypes import wintypes as w
from hashlib import sha256
import os
from pathlib import Path
import stat

import boundary
import selected_input as selection

try:
    LOAD=sha256(Path(__file__).read_bytes()).hexdigest()
except OSError:
    LOAD=None


def check(ok):
    if not ok:raise ValueError("Working-copy destination held.")


class BasicInfo(c.Structure):
    _fields_=[("created",c.c_longlong),("accessed",c.c_longlong),("modified",c.c_longlong),
              ("changed",c.c_longlong),("attributes",w.DWORD)]


class Info(c.Structure):
    _fields_=[("attributes",w.DWORD),("created",w.FILETIME),("accessed",w.FILETIME),("modified",w.FILETIME),
              ("volume",w.DWORD),("high",w.DWORD),("low",w.DWORD),("links",w.DWORD),
              ("index_high",w.DWORD),("index_low",w.DWORD)]


def api():
    check(os.name=="nt" and c.sizeof(c.c_void_p)==8)
    k=c.WinDLL("kernel32",use_last_error=True)
    k.CreateFileW.restype=w.HANDLE
    k.CreateFileW.argtypes=[w.LPCWSTR,w.DWORD,w.DWORD,c.c_void_p,w.DWORD,w.DWORD,w.HANDLE]
    k.GetFileInformationByHandle.argtypes=[w.HANDLE,c.POINTER(Info)]
    k.GetFileInformationByHandleEx.argtypes=[w.HANDLE,c.c_int,c.c_void_p,w.DWORD]
    k.SetFileInformationByHandle.argtypes=[w.HANDLE,c.c_int,c.c_void_p,w.DWORD]
    k.SetFilePointerEx.argtypes=[w.HANDLE,c.c_longlong,c.c_void_p,w.DWORD]
    k.CloseHandle.argtypes=k.FlushFileBuffers.argtypes=[w.HANDLE]
    k.GetCurrentProcess.restype=w.HANDLE
    k.DuplicateHandle.argtypes=[w.HANDLE,w.HANDLE,w.HANDLE,c.POINTER(w.HANDLE),w.DWORD,w.BOOL,w.DWORD]
    k.ReadFile.argtypes=k.WriteFile.argtypes=[w.HANDLE,c.c_void_p,w.DWORD,c.POINTER(w.DWORD),c.c_void_p]
    return k


class File:
    def __init__(self,k,handle,mode):
        self.k=k
        self.h=handle
        self.mode=mode

    def source_metadata(self):
        # Duplicate the held handle, never reopen a pathname to identify or read.
        import msvcrt
        check(self.mode=="source")
        process=self.k.GetCurrentProcess()
        duplicate=w.HANDLE()
        check(self.k.DuplicateHandle(process,self.h,process,c.byref(duplicate),0,False,2))
        try:
            fd=msvcrt.open_osfhandle(duplicate.value,os.O_RDONLY|os.O_BINARY)
        except BaseException:
            self.k.CloseHandle(duplicate)
            raise
        try:
            meta=selection._stat(os.fstat(fd))
            # On this Windows runtime the existing selection's st_ctime_ns
            # is the native creation time, while fstat can expose change time.
            # Read FileBasicInfo from the SAME held handle, not a pathname.
            # Full pathname metadata is independently rechecked while the
            # ancestor chain and exact source handle are pinned.
            basic=BasicInfo()
            check(self.k.GetFileInformationByHandleEx(self.h,0,c.byref(basic),c.sizeof(basic)))
            epoch=116444736000000000
            meta["ctime_ns"]=(basic.created-epoch)*100
            meta["mtime_ns"]=(basic.modified-epoch)*100
            meta["attributes"]=basic.attributes
            return meta
        finally:
            os.close(fd)

    def identity(self,directory=False):
        i=Info()
        check(self.k.GetFileInformationByHandle(self.h,c.byref(i)))
        check(not i.attributes & selection._HIDDEN_SYSTEM_REPARSE and bool(i.attributes & 0x10)==directory)
        index=i.index_high<<32 | i.index_low
        check(index and (directory or i.links==1 and not i.high and i.low<=131072))
        return dict(volume=i.volume,index=str(index),created=str(i.created.dwHighDateTime<<32 | i.created.dwLowDateTime))

    def write(self,raw):
        size=w.DWORD()
        check(0<len(raw)<=131072 and self.k.WriteFile(self.h,raw,len(raw),c.byref(size),None)
              and size.value==len(raw) and self.k.FlushFileBuffers(self.h))

    def read(self):
        before=self.identity()
        buf=c.create_string_buffer(131073)
        size=w.DWORD()
        check(self.k.SetFilePointerEx(self.h,0,None,0) and
              self.k.ReadFile(self.h,buf,len(buf),c.byref(size),None) and
              size.value<=131072 and self.identity()==before)
        return buf.raw[:size.value]

    def publish(self,path):
        # FileRenameInfo, absolute destination. ReplaceIfExists is always FALSE.
        class Rename(c.Structure):
            _fields_=[("replace",w.DWORD),("root",w.HANDLE),("length",w.DWORD),("name",w.WCHAR*260)]
        info=Rename()
        info.name=str(path)
        info.length=len(str(path).encode("utf-16-le"))
        check(self.k.SetFileInformationByHandle(self.h,3,c.byref(info),c.sizeof(info)))

    def discard(self,expected):
        # FileDispositionInfo addresses only the already verified open object.
        check(self.identity()==expected)
        flag=c.c_ubyte(1)
        check(self.k.SetFileInformationByHandle(self.h,4,c.byref(flag),c.sizeof(flag)))


@contextmanager
def opened(path,mode):
    k=api()
    directory=mode=="directory"
    check(mode in ("directory","new","open","withdraw","source"))
    access=0x80 if directory else 0x80000000
    if mode in ("new","withdraw"):access|=0x10000  # DELETE for handle rename/disposition
    if mode=="new":access|=0x40000000
    # No file sharing. Ancestor handles deny delete/rename while pinned.
    h=k.CreateFileW(str(path),access,3 if directory else 1 if mode=="source" else 0,None,1 if mode=="new" else 3,
                    0x00200000 | (0x02000000 if directory else 0),None)
    check(h and h!=c.c_void_p(-1).value)
    try:
        handle=File(k,h,mode)
        handle.identity(directory)
        yield handle
    finally:
        check(k.CloseHandle(h))


@contextmanager
def locked(root):
    root=selection._fixed_path(str(root))
    check(len(str(root))<185 and root.parent!=Path(root.anchor))
    with ExitStack() as locks:
        chain=[]
        for folder in (*reversed(root.parents),root):
            if folder==Path(root.anchor):continue
            check(not getattr(folder.lstat(),"st_file_attributes",0)&selection._HIDDEN_SYSTEM_REPARSE)
            check(stat.S_ISDIR(selection._plain(folder).st_mode))
            handle=locks.enter_context(opened(folder,"directory"))
            chain.append(handle.identity(True))
        check(boundary.destination(root,root)==root)
        yield chain


def child(root,name):
    check(Path(name).name==name and selection._safe_component(name))
    path=selection._fixed_path(str(root/name))
    check(path.parent==root and len(str(path))<259)
    return path


def absent(path):
    try:path.lstat()
    except FileNotFoundError:
        boundary.destination(path.parent,path)
        return
    raise ValueError("Destination occupied.")


@contextmanager
def publish(root,temp,target,raw,record_identity):
    check(temp.parent==target.parent==root and temp!=target)
    absent(temp);absent(target)
    with opened(temp,"new") as handle:
        identity=handle.identity()
        publishing=False
        try:
            record_identity(identity)
            handle.write(raw)
            check(handle.read()==raw)
            absent(target)
            # Once a rename is attempted, a later exception cannot establish
            # whether the exact object was published or a DB commit succeeded.
            publishing=True
            handle.publish(target)
            check(handle.identity()==identity and handle.read()==raw)
            yield handle,identity
        except BaseException:
            if not publishing:handle.discard(identity)
            raise
