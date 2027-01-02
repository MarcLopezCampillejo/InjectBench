"""This PC: what the web shows at the top, and to tell which models fit in its GPU."""
import os
import platform
import subprocess
from contextlib import suppress
from pathlib import Path

from injectbench.runtimes import huggingface, lmstudio, ollama
from injectbench.runtimes.base import RuntimeAdapterError


def hardware():
    """This PC and the size of each downloaded model. The engines decide the rest (GPU layers, threads) themselves."""
    return {
        "gpus": gpus(),
        "cpu": cpu_name(),
        "threads": os.cpu_count(),
        "memory": os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"),
        "model_sizes": model_sizes(),
    }


def gpus():
    """Name and memory (bytes) of each NVIDIA GPU; none without nvidia-smi (AMD and Apple are not detected)."""
    try:
        result = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                                capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return []
    found = []
    for line in result.stdout.splitlines():  # NVIDIA GeForce RTX 3050 Ti Laptop GPU, 4096
        name, mib = line.rsplit(", ", 1)
        found.append({"name": name, "memory": int(mib) * 2**20})
    return found


def cpu_name():
    with suppress(OSError):  # Linux and WSL
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    return platform.processor() or None


def model_sizes():
    """{model: bytes}, without the engines that do not answer."""
    sizes = {}
    with suppress(RuntimeAdapterError):
        for m in ollama.downloaded():
            sizes[ollama.untagged(m["name"])] = m["size"]
    with suppress(RuntimeAdapterError):
        for m in lmstudio.models():
            sizes[m["key"]] = m["size_bytes"]
    for m in huggingface.details():
        sizes[m["name"]] = m["size"]  # unquantized: 4-bit takes about a quarter
    return sizes
