"""Scoped bounded-advice loader with final resource recheck.
The cold-load method matches the source-pinned generic Lane.load, except
for one mandatory callback immediately before process creation. The generic
loader and its historical release manifest remain byte-for-byte unchanged.
"""
import hashlib
import http.client
import os
import secrets
import socket
import subprocess
import time
from coding.models import Lane, EXE, DLL, LARGE, PROFILES, PINS, FLAGS, verify_runtime, free_vram, ResourceWait


class GuardedLane(Lane):
    def __init__(self, before_launch):
        super().__init__()
        if not callable(before_launch):
            raise ValueError("Mandatory pre-launch resource check")
        self.before_launch = before_launch

    def load(self, profile):
        raise ValueError("Local model runtime is not admitted in this public source distribution")
        if profile == self.profile:
            return
        self.close()
        model, adapter = PROFILES[profile]
        verify_runtime()
        for path in (EXE,model,adapter):
            if path and path not in self.checked:
                with path.open("rb") as f:
                    if hashlib.file_digest(f,"sha256").hexdigest() != PINS[path]:
                        raise ValueError("Model/runtime pin mismatch: "+path.name)
                self.checked.add(path)
        need = 7000 if model == LARGE else 3500
        if (free_vram() or 0) < need:
            raise ResourceWait(f"Need {need} MiB free on GPU 0")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            self.port = sock.getsockname()[1]
        self.key = secrets.token_hex(24)
        env = {k:v for k,v in os.environ.items() if k.upper() in
               "SYSTEMROOT WINDIR TEMP TMP USERPROFILE LOCALAPPDATA APPDATA SYSTEMDRIVE PROGRAMDATA NUMBER_OF_PROCESSORS".split()}
        env["PATH"] = str(DLL)+";"+os.environ["SYSTEMROOT"]+"\\System32"
        args = [str(EXE),"-m",str(model),"--host","127.0.0.1","--port",str(self.port),
                "--alias",profile,"-c","4096","-np","1","-ctk","q8_0","-ctv","q8_0",
                "--cache-ram","0","--load-mode","none","-fa","on","-ngl","99","-t","6","--jinja","--fit","off","--min-p","0",
                "--api-key",self.key]
        if adapter:
            args += ["--lora-scaled",os.path.relpath(adapter,EXE.parent)+":1.0"]
        self.before_launch(profile)
        self.process = subprocess.Popen(args,cwd=EXE.parent,env=env,creationflags=FLAGS,
            stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        for _ in range(360):
            if self.process.poll() is not None:
                raise RuntimeError("Prism startup failed for "+profile)
            try:
                if self.request("/v1/models",timeout=1)["data"][0]["id"] == profile:
                    self.profile = profile
                    return
            except (OSError, http.client.HTTPException):
                pass
            time.sleep(.25)
        raise TimeoutError("Local model startup timed out")
