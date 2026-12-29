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
        meta = gguf_metadata(path)
        arch = meta.get("general.architecture")
        return {"format": "gguf", "files": [path], "base": None, "size": path.stat().st_size, "name": meta.get("general.name") or path.stem,
                "architecture": arch, "context": meta.get(f"{arch}.context_length"), "chat_template": "tokenizer.chat_template" in meta}
    if path.is_dir() and (path / "config.json").exists() and any(path.glob("*.safetensors")):
        config = json.loads((path / "config.json").read_text())
        tokenizer = path / "tokenizer_config.json"
        files = [p for p in path.iterdir() if p.suffix in (".json", ".safetensors", ".jinja", ".model")]
        return {"format": "safetensors", "files": files, "base": None, "size": sum(p.stat().st_size for p in files), "name": path.name,
                "architecture": (config.get("architectures") or [config.get("model_type")])[0],
                "context": config.get("max_position_embeddings"),
                "chat_template": (path / "chat_template.jinja").exists()
                or (tokenizer.exists() and "chat_template" in json.loads(tokenizer.read_text()))}
    if path.is_dir() and (path / "adapter_config.json").exists() and any(path.glob("*.safetensors")):
        adapter = json.loads((path / "adapter_config.json").read_text())
        return {"format": "lora", "files": list(path.glob("*.safetensors")), "name": path.name,
                "size": sum(p.stat().st_size for p in path.glob("*.safetensors")), "architecture": adapter.get("peft_type"),
                "base": adapter.get("base_model_name_or_path"), "context": None,
                "chat_template": (path / "tokenizer_config.json").exists() or None}  # None: the base model's
    raise ValueError(f"{path} is neither a .gguf file nor a Hugging Face folder with config.json and .safetensors "
                     "(PyTorch .bin/.pt are not accepted: loading them can run code)")
