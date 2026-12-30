"""Windows supervisor for one reviewed, data-only proposal template."""
import ctypes, json, os, subprocess, sys, tempfile, threading, time
from pathlib import Path
import boundary, hashlib

SCRIPT=Path(__file__).resolve().with_name("proposal_worker.py")
def pin():
    if SCRIPT.resolve()!=SCRIPT:raise ValueError("Worker redirected")
    return hashlib.sha256(SCRIPT.read_bytes()).hexdigest()

def run(request,expected,guard=lambda:None,seconds=4):
    payload=json.dumps(request,allow_nan=False).encode()
    if len(payload)>400000 or pin()!=expected:raise ValueError("Proposal bounds or version")
    if os.name!="nt":raise RuntimeError("Requires Windows containment")
    guard()
    end=time.monotonic()+min(8,seconds)
    env={k:os.environ[k] for k in ("SYSTEMROOT","WINDIR")}
    with tempfile.TemporaryDirectory(dir=boundary.HERE/"var") as cwd:
        cmd=[sys._base_executable,"-I","-S","-B",str(SCRIPT)]
        with subprocess.Popen(cmd,cwd=cwd,env=env,stdin=-1,stdout=-1,stderr=-1,
                creationflags=subprocess.DETACHED_PROCESS) as proc,boundary.contained(proc,False,True) as job,boundary.watchdog(proc,job,end):
            buffers=[bytearray(),bytearray()]
            def drain(pipe,buf):
                while block:=pipe.read1(8192):
                    buf.extend(block)
                    if len(buf)>524288:return
            def send():
                try:proc.stdin.write(payload)
                except BrokenPipeError:pass
                finally:proc.stdin.close()
            threads=[threading.Thread(target=drain,args=pair,daemon=True) for pair in zip((proc.stdout,proc.stderr),buffers)]
            threads.append(threading.Thread(target=send,daemon=True))
            for t in threads:t.start()
            while proc.poll() is None or any(t.is_alive() for t in threads):
                guard()
                if time.monotonic()>=end:raise TimeoutError("Proposal deadline")
                if max(map(len,buffers))>524288:raise ValueError("Output limit")
                time.sleep(.01)
            guard()
            if time.monotonic()>=end or proc.returncode==124:raise TimeoutError("Late proposal")
            if max(map(len,buffers))>524288:raise ValueError("Output limit")
            # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION, x64.
            stats=ctypes.create_string_buffer(48)
            if not ctypes.WinDLL("kernel32").QueryInformationJobObject(job,1,stats,len(stats),None):
                raise RuntimeError("Missing process accounting")
            processes=ctypes.c_uint32.from_buffer(stats,36).value
            if processes!=1 or proc.returncode or buffers[1] or any(Path(cwd).iterdir()) or pin()!=expected:
                raise ValueError(f"Worker exit {proc.returncode}, count {processes}, stderr {len(buffers[1])}, write or drift")
            reply=json.loads(buffers[0])
            if "hold" in reply:raise ValueError(reply["hold"])
            return reply["value"],dict(processes=processes,output_bytes=len(buffers[0]),
                cpu_seconds=sum(ctypes.c_int64.from_buffer(stats,i).value for i in (0,8))/1e7)
