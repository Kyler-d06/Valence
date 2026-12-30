"""Explicit FEMTO trial registration, held until a separately reviewed trusted runtime exists.

Pinned historical receipt: comparison-manifest.json SHA256 below. This module
has no runtime launch or signature bypass path. A replacement runtime requires
a new reviewed code and evidence change, not a user-configurable switch.
"""
from pathlib import Path
from types import MappingProxyType
import hashlib

PROFILE="femto"
MODEL_ROOT=Path(__file__).resolve().parent/"var/models"
MODEL=MODEL_ROOT/"femto-mini-1.0_26B.gguf"
MODEL_BYTES=6189035712
MODEL_PIN="8c4fbcf7c008b4f610a2fcb0e17a3e0014a318a8095de519972a1b60c8243c8e"
RUNTIME=MODEL_ROOT/"femto-runtime-inno670/app/llama"
EVIDENCE_PIN="dbf369aed8ce104b41e3f6b4997ac0234abccb38d01ce4a5c89194c9c6602731"
RUNTIME_PINS=MappingProxyType({
    "concrt140.dll": "2405355f0a58067b258f8df33c327e3a3d716eaac5a3a5aebb757842d85bd376",
    "cublas64_13.dll": "db5a1d5a0ed0ef126e005fc7449d3584353aaeb8739a18d716fe74be1254a3da",
    "cublasLt64_13.dll": "ca478e1ea932f883ef4fc284f8f33d910079df4e77f9a2ec38d9b4387795f96f",
    "cudart64_13.dll": "16ab35d8150b6105b7e49da264d360db4ece090157ad48d226c1dc7254136008",
    "ggml-base.dll": "f2b15a7179d7d7b7aee327fb19870fcd9c3483ba7b22962a2e51f526129e3ae6",
    "ggml-cpu.dll": "1e30a4a752786d161aa74a8382c5fff9ac4eb520213a6f632b560f6579e97a88",
    "ggml-cuda.dll": "a69a192b5df452e7ae9ba95d1434f209f0c07e3c11409aca7d3cb8dbb50b6765",
    "ggml.dll": "260c22355a7df1a37faa2c40fe5962ff98ce3f83485c0ab05e02ab83ddb97024",
    "llama-common.dll": "c1699c5dd58c52a3fd4487df7919a956df0781b520b5ec85ab33d96a3ca07385",
    "llama-server-impl.dll": "9f4a7c655a7e2c6f39b6c5cbe4e4ba93a1dd7f09b611542cd0b02f0a81773fb1",
    "llama-server.exe": "29e476ccba798d0e8202288cb9d1c64f171f9cf1c2243fcc122d1b5f91c0b2cf",
    "llama.dll": "b3d7c6383c60f99ab5f344980408f438bc015fc694dbbb59711deadeb632d94e",
    "msvcp140.dll": "0f885b509a685d2bbfa652fed26b5fb31d88fbdab0a978c641d1c7b8aa460aa9",
    "msvcp140_1.dll": "bfad5aef4c63a669e3c140655cdfdf395b6c979b400a447bd5dcb65ed8826c3d",
    "msvcp140_2.dll": "3ea06f0ee098b4823cb79599df3780e7f23cce52c19aac31d2a0d47efe33a5e9",
    "msvcp140_atomic_wait.dll": "640b2aefced484d0368eea5bdd06addd0658a3a70a49256e560d6923b404a479",
    "msvcp140_codecvt_ids.dll": "f2069a52880ec885ee7f0511186100eb7fada0411a2b4948fafea7735b878a18",
    "mtmd.dll": "4d304d2e729f94d1871629261bcec8bd2706fe8854554c9380b1e9818a6eaa09",
    "vccorlib140.dll": "19839407c3fdbc824e5bce189bf68ddf8097f12ec28b757797ffa0415c144ddd",
    "vcruntime140.dll": "d5e4d9a3e835fa679450145d6a7d94e36573a509317111904d9b3712c30d9066",
    "vcruntime140_1.dll": "1f2d41c4aa5db0bc33ebf7b66d72943a817d7ce6cbe880502a9403823633093f",
    "vcruntime140_threads.dll": "219915cf20822f34d5e7c1fdd4e21ae7f3396881096c51036225fb8f84b47afa"
})
FLOOR=(8200,7800)
HOLD="FEMTO is not admitted in this public source distribution"

def status():
    """The source-pinned review disposition, not a live signature probe."""
    return dict(model=PROFILE,name="FEMTO Mini 1.0 26B",state="held",reason=HOLD,
                explicit_only=True,ranking=False,inference_proven=False,model_pin=MODEL_PIN,
                evidence_pin=EVIDENCE_PIN,ram_free_mib=FLOOR[0],vram_free_mib=FLOOR[1])

def verify_payload():
    raise ValueError(HOLD)
