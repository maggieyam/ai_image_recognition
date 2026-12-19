"""
The GPU the networks run on: CUDA (the Jetson) or Metal (a Mac with Apple
silicon). There's no falling back to the CPU: without a usable GPU, the app
stops as it starts and says why, rather than quietly running slowly.

Three small networks are exceptions: YuNet and SCRFD always run on the CPU
(yunet.py, scrfd.py), and Piper does on a Mac (piper.py).
"""
import platform
import threading

import torch

# Half precision: half the memory, which the Jetson shares between its CPU
# and GPU. Florence-2 wrote the same words with it on the pictures tried, and
# CLIP's moods moved by at most 0.003.
DTYPE = torch.float16
# Held while PyTorch uses the GPU. Metal isn't safe to use from several
# threads: without this, two requests at once crash the whole server ("A
# command encoder is already encoding to this command buffer"). Results leave
# the GPU before it's let go, so nothing outside the networks needs it.
LOCK = threading.Lock()


class NoGPU(RuntimeError):
    """There's no GPU to run on, or something was installed without support for it."""


def find():
    """The GPU PyTorch runs on: "cuda" or "mps" (Metal). Raises NoGPU if there's neither."""
    if torch.cuda.is_available():
        return "cuda"
    # Not on Intel Macs: llama.cpp's Metal returns garbage on their AMD GPUs.
    if torch.backends.mps.is_available() and platform.machine() == "arm64":
        return "mps"
    raise NoGPU(
        "PyTorch can't find a GPU. This app needs a Mac with Apple silicon, or an NVIDIA GPU and "
        "a PyTorch built with CUDA (on a Jetson, see the README)."
    )


def use_for_onnx(session):
    """Move an ONNX Runtime session to the GPU. Raises NoGPU if ONNX Runtime can't use it."""
    if find() == "cuda":
        provider, options = "CUDAExecutionProvider", {}
    else:
        provider, options = "CoreMLExecutionProvider", {"ModelFormat": "MLProgram", "MLComputeUnits": "CPUAndGPU"}
    # The CPU provider is only for the operations the GPU one doesn't have.
    session.set_providers([provider, "CPUExecutionProvider"], [options, {}])
    check_onnx(session, provider)


def check_onnx(session, provider="CUDAExecutionProvider"):
    """Raise NoGPU unless `session` uses `provider`: ONNX Runtime falls back to the CPU by itself."""
    if provider not in session.get_providers():
        raise NoGPU(
            f"ONNX Runtime can't use the GPU ({provider}). On NVIDIA it needs onnxruntime-gpu "
            "in place of onnxruntime (on a Jetson, see the README)."
        )
