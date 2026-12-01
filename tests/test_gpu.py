import pytest
import torch

from brain.networks import gpu


def machine(monkeypatch, cuda=False, mps=False, arch="arm64"):
    monkeypatch.setattr(torch.cuda, "is_available", lambda: cuda)
    monkeypatch.setattr(torch.backends.mps, "is_available", lambda: mps)
    monkeypatch.setattr(gpu.platform, "machine", lambda: arch)


def test_it_runs_on_cuda_or_on_metal(monkeypatch):
    machine(monkeypatch, cuda=True, arch="aarch64")
    assert gpu.find() == "cuda"
    machine(monkeypatch, mps=True)
    assert gpu.find() == "mps"


@pytest.mark.parametrize("here", [{}, {"mps": True, "arch": "x86_64"}])  # no GPU; an Intel Mac
def test_it_never_falls_back_to_the_cpu(monkeypatch, here):
    machine(monkeypatch, **here)
    with pytest.raises(gpu.NoGPU):
        gpu.find()


class FakeSession:
    """An ONNX Runtime session: like the real one, it drops providers it wasn't built with."""

    def __init__(self, built_with):
        self.built_with, self.providers = built_with, ["CPUExecutionProvider"]

    def set_providers(self, providers, options):
        assert len(providers) == len(options)
        self.providers = [p for p in providers if p in self.built_with]

    def get_providers(self):
        return self.providers


@pytest.mark.parametrize(
    "here, provider",
    [({"cuda": True}, "CUDAExecutionProvider"), ({"mps": True}, "CoreMLExecutionProvider")],
)
def test_an_onnx_model_moves_to_the_gpu_or_says_it_cant(monkeypatch, here, provider):
    machine(monkeypatch, **here)
    session = FakeSession([provider, "CPUExecutionProvider"])
    gpu.use_for_onnx(session)
    assert session.get_providers()[0] == provider
    with pytest.raises(gpu.NoGPU, match=provider):
        gpu.use_for_onnx(FakeSession(["CPUExecutionProvider"]))
