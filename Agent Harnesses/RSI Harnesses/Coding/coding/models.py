"""One ephemeral authenticated Prism server, using fixed local launch settings."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
PRISM = ROOT / "var/runtime"
EXE = ROOT / "var/runtime/llama-server.exe"
DLL = PRISM / "cudart-llama-bin-win-cuda-13.3-x64"
MODELS = ROOT / "var/models"
PINS = {
    EXE: "6b611f120e1d373f2ebfc95dfc627666cc17b89774acf5cdcbcddf8eab518369",
    PRISM / "Ternary-Bonsai-2-9B-PTQ1_0.gguf": "3561df7ac7d26a71ffa991ac2db740b10841c3a350aa2676ccd3ff5d428b4e8b",
    MODELS / "Ternary-Bonsai-2.5-27B-PTQ1_0.gguf": "929560ec9d37cf3cadd4b00cc87b51c570082a628dd830b4692dc0b2ed18dbbe",
    MODELS / "optional-model-adapter.gguf": "861b9c099fb5cd81438ba85bad30590847c777b1e18112586be7f4f9ae5fb07b",
    ROOT / "var/models/27b.gguf": "3d51c4c275a27226d46354a37dd49f29226d4dc5295a6bb8f05be5593dd5c81d",
}
_, SMALL, LARGE, SMALL_LORA, LARGE_LORA = PINS
PROFILES = {"9b": (SMALL,None), "27b": (LARGE,None),
            "9b-alt": (SMALL,SMALL_LORA), "27b-alt": (LARGE,LARGE_LORA)}
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class ResourceWait(Exception):
    pass


def free_vram():
    return None


def verify_runtime():
    raise ResourceWait("Public distribution has no admitted local model runtime")


class Lane:
    def __init__(self):
        self.process = self.profile = None
        self.checked = set()

    def close(self):
        p = self.process
        if p and p.poll() is None:
            p.kill()
            p.wait(timeout=10)
        self.process = self.profile = None

    def request(self, route, data=None, timeout=90):
        conn = http.client.HTTPConnection("127.0.0.1",self.port,timeout=timeout)
        try:
            conn.request("POST" if data else "GET",route,json.dumps(data) if data else None,
                         {"Authorization":"Bearer "+self.key,"Content-Type":"application/json"})
            res = conn.getresponse()
            if res.status != 200:
                raise OSError(f"Local model HTTP {res.status}")
            return json.loads(res.read(65536))
        finally:
            conn.close()

    def load(self, profile):
        raise ResourceWait("Public distribution has no admitted local model runtime")

    def ask(self, profile, prompt):
        self.load(profile)
        if len(prompt.encode()) > 2600:
            raise ValueError("Context budget exceeded")
        result = self.request("/v1/chat/completions",dict(model=profile,temperature=0,seed=42,
            max_tokens=900,cache_prompt=False,reasoning_effort="none",
            chat_template_kwargs={"enable_thinking":False},messages=[
                {"role":"system","content":"Repair only the given JavaScript function. Return its body alone, without signature, markdown or explanation. No external tools."},
                {"role":"user","content":prompt}]))
        choice = result["choices"][0]
        return choice["message"].get("content") or "", choice["finish_reason"], result["usage"]
