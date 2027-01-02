"""What a model file a user has holds, read without loading it: a GGUF, a Hugging Face folder with safetensors or a
LoRA adapter."""
import json
import struct
from pathlib import Path

GGUF_TYPES = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i", 6: "f", 7: "?", 10: "Q", 11: "q", 12: "d"}  # 8 string, 9 array


def gguf_metadata(path):
    """The key-value header of a GGUF file (github.com/ggml-org/ggml/blob/master/docs/gguf.md); arrays (the
    tokenizer's vocabulary) are read past, as None."""
    with open(path, "rb") as f:
        def read(fmt):
            return struct.unpack("<" + fmt, f.read(struct.calcsize(fmt)))[0]

        def string():
            return f.read(read("Q")).decode(errors="replace")

        def value(kind):
            if kind == 8:
                return string()
            if kind == 9:
                item, count = read("I"), read("Q")
                for _ in range(count):
                    value(item)
                return None
            return read(GGUF_TYPES[kind])

        if f.read(4) != b"GGUF":
            raise ValueError(f"{path} is not a GGUF file")
        read("I"), read("Q")  # version, number of tensors
        return {string(): value(read("I")) for _ in range(read("Q"))}


def inspect(path):
    """Format, files, size, architecture, context and whether it brings a chat template: without one the model
    answers badly. Weights only: PyTorch .bin/.pt (pickle) can run code when loaded, and are refused."""
    path = Path(path).expanduser()
    if path.is_file() and path.suffix == ".gguf":
        return inspect_gguf(path)
    if path.is_dir() and any(path.glob("*.safetensors")):
        if (path / "config.json").exists():
            return inspect_folder(path)
        if (path / "adapter_config.json").exists():
            return inspect_lora(path)
    raise ValueError(f"{path} is neither a .gguf file nor a Hugging Face folder with config.json and .safetensors "
                     "(PyTorch .bin/.pt are not accepted: loading them can run code)")


def inspect_gguf(path):
    meta = gguf_metadata(path)
    architecture = meta.get("general.architecture")
    return {
        "format": "gguf",
        "files": [path],
        "base": None,
        "size": total_size([path]),
        "name": meta.get("general.name") or path.stem,
        "architecture": architecture,
        "context": meta.get(f"{architecture}.context_length"),
        "chat_template": "tokenizer.chat_template" in meta,
    }


def inspect_folder(path):
    config = json.loads((path / "config.json").read_text())
    files = [file for file in path.iterdir() if file.suffix in (".json", ".safetensors", ".jinja", ".model")]
    tokenizer = path / "tokenizer_config.json"
    in_tokenizer = tokenizer.exists() and "chat_template" in json.loads(tokenizer.read_text())
    return {
        "format": "safetensors",
        "files": files,
        "base": None,
        "size": total_size(files),
        "name": path.name,
        "architecture": (config.get("architectures") or [config.get("model_type")])[0],
        "context": config.get("max_position_embeddings"),
        "chat_template": in_tokenizer or (path / "chat_template.jinja").exists(),
    }


def inspect_lora(path):
    adapter = json.loads((path / "adapter_config.json").read_text())
    files = list(path.glob("*.safetensors"))
    return {
        "format": "lora",
        "files": files,
        "base": adapter.get("base_model_name_or_path"),
        "size": total_size(files),
        "name": path.name,
        "architecture": adapter.get("peft_type"),
        "context": None,
        "chat_template": (path / "tokenizer_config.json").exists() or None,  # None: the base model's
    }


def total_size(files):
    return sum(file.stat().st_size for file in files)
