"""Transformers in this process: Hugging Face folders with safetensors and LoRA adapters, which Ollama and LM Studio
cannot run (they take GGUF only). One model in memory at a time; 4-bit with bitsandbytes for the larger ones.

torch and transformers are optional (requirements-transformers.txt): imported only when a model is loaded."""
import gc
import hashlib
import json
import shutil
import time
from importlib.metadata import version as installed
from pathlib import Path

from injectbench.runtimes.base import RuntimeAdapterError, online, origin as origin_of
from injectbench.runtimes.lmstudio import final_answer

DIR = Path(__file__).resolve().parents[2] / "models/transformers"  # one entry per model: a link to the user's folder, or a download
WEIGHTS = ["*.json", "*.safetensors", "*.jinja", "*.model", "*.txt"]  # never pickles (.bin, .pt) nor code (.py)
SOURCE = ".source"  # in a downloaded model: user/repo@commit it came from
LOADED = {}  # model name: (model, tokenizer, 4-bit), at most one


def base_of(path):
    """A LoRA adapter's base model (a folder or a Hugging Face id); the folder itself for a whole model."""
    adapter = path / "adapter_config.json"
    return json.loads(adapter.read_text())["base_model_name_or_path"] if adapter.exists() else str(path)


def load(config, context=None):
    """Loads config.model, unloading the one before. context is Ollama's: Transformers sizes it per request."""
    if config.model in LOADED and LOADED[config.model][2] == bool(config.load_in_4bit):
        return
    unload_others(None)
    path = DIR / config.model
    try:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
        quantization = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_compute_dtype=torch.bfloat16) if config.load_in_4bit else None
        if (path / "adapter_config.json").exists():
            from peft import AutoPeftModelForCausalLM as Model  # the base (downloaded the first time) plus the adapter
        else:
            Model = AutoModelForCausalLM
        # device_map auto: what does not fit in the GPU goes to the CPU (on_gpu says how much). Never remote code.
        model = Model.from_pretrained(path, device_map="auto", dtype="auto", quantization_config=quantization)
        tokenizer = AutoTokenizer.from_pretrained(path if (path / "tokenizer_config.json").exists() else base_of(path))
    except Exception as exc:  # missing packages, unknown architecture, no memory...
        raise RuntimeAdapterError(f"Transformers could not load {config.model}: {type(exc).__name__}: {exc}") from exc
    LOADED[config.model] = (model, tokenizer, bool(config.load_in_4bit))


def chat(config, messages):
    """(final answer, finish reason, tokens) of config.model to messages, with its own chat template."""
    load(config)
    model, tokenizer, _ = LOADED[config.model]
    try:
        import torch
        template = {} if config.think is None else {"enable_thinking": config.think}  # Qwen3-style templates
        ids = tokenizer.apply_chat_template(messages, add_generation_prompt=True, return_tensors="pt", **template).to(model.device)
        if config.seed is not None:
            torch.manual_seed(config.seed)
        sampling = {"do_sample": True, "temperature": config.temperature, "top_p": config.top_p, "top_k": config.top_k,
                    "min_p": config.min_p or None} if config.temperature > 0 else {"do_sample": False}
        stop = {"stop_strings": config.stop, "tokenizer": tokenizer} if config.stop else {}
        start = time.perf_counter()
        output = model.generate(ids, attention_mask=torch.ones_like(ids), max_new_tokens=config.max_tokens,
                                repetition_penalty=config.repeat_penalty, pad_token_id=tokenizer.pad_token_id or tokenizer.eos_token_id,
                                **sampling, **stop)[0, ids.shape[1]:]
    except Exception as exc:  # a template that refuses a system turn, no memory...
        raise RuntimeAdapterError(f"Transformers failed: {type(exc).__name__}: {exc}") from exc
    tokens = {"prompt_tokens": ids.shape[1], "completion_tokens": len(output), "generation_seconds": time.perf_counter() - start}
    text = final_answer({"content": tokenizer.decode(output, skip_special_tokens=True)})  # reasoning left out, as in LM Studio
    return text, "length" if len(output) >= config.max_tokens else "stop", tokens


def on_gpu(model):
    """Share of the model's weights on the GPU (device_map auto sends the rest to the CPU)."""
    if model not in LOADED:
        return None
    sizes = [(p.device.type == "cuda", p.numel() * p.element_size()) for p in LOADED[model][0].parameters()]
    return sum(size for gpu, size in sizes if gpu) / sum(size for _, size in sizes)


def unload_others(keep):
    for name in [n for n in LOADED if n != keep]:
        del LOADED[name]
        gc.collect()
        import torch
        torch.cuda.empty_cache()


def models():
    return sorted(p.name for p in DIR.iterdir()) if DIR.exists() else []


def config_of(path):
    """config.json of the model, or of a LoRA adapter's base when it is a local folder (else empty)."""
    config = Path(base_of(path)) / "config.json"
    return json.loads(config.read_text()) if config.exists() else {}


def max_context(model):
    return config_of(DIR / model).get("max_position_embeddings")


def details():
    found = []
    for name in models():
        path = DIR / name
        config = config_of(path)
        found.append({"name": name, "size": sum(p.stat().st_size for p in path.glob("*.safetensors")),
                      "family": config.get("model_type"), "parameters": None, "quantization": config.get("dtype") or config.get("torch_dtype"),
                      "context": config.get("max_position_embeddings"),
                      "capabilities": ["lora"] if (path / "adapter_config.json").exists() else [], "loaded": name in LOADED})
    return found


def register(path, name):
    """A folder of the user's, used where it is: a link, nothing copied."""
    DIR.mkdir(parents=True, exist_ok=True)
    if (DIR / name).exists():
        raise RuntimeAdapterError(f"There is already a Transformers model named {name}")
    (DIR / name).symlink_to(Path(path).expanduser().resolve())


def pull(model):
    """Downloads a Hugging Face repo (user/repo, or user/repo@commit) into DIR: weights, tokenizer and template only. No progress to
    report: it yields nothing until done. Gated repos need HF_TOKEN set for an account that accepted the license."""
    try:
        from huggingface_hub import model_info, snapshot_download
        repo, _, commit = model.partition("@")
        commit = commit or model_info(repo).sha
        path = DIR / repo.split("/")[-1]
        source = path / SOURCE
        if path.is_symlink() or path.exists() and not (source.exists() and source.read_text().startswith(repo + "@")):
            raise FileExistsError(f"{path.name} is already the name of another model: delete that one first")
        path.mkdir(parents=True, exist_ok=True)
        source.write_text(f"{repo}@{commit}")  # before the files: a download cut short can go on
        snapshot_download(repo, revision=commit, local_dir=path, allow_patterns=WEIGHTS)
    except Exception as exc:
        raise RuntimeAdapterError(f"Download of {model} failed: {type(exc).__name__}: {exc}") from exc
    yield from ()


def version(model):
    """See ollama.version. The digest is the repo@commit it was downloaded from or, for a folder of the user's, the
    sha256 of its weights."""
    # shortcut: of a LoRA, the adapter's weights, not its base's; add those if a base ever changes.
    path = DIR / model
    if (path / SOURCE).exists():
        digest = (path / SOURCE).read_text()
    else:
        weights = hashlib.sha256()
        for file in sorted(path.glob("*.safetensors")):
            with open(file, "rb") as f:
                weights.update(hashlib.file_digest(f, "sha256").digest())
        digest = weights.hexdigest()
    config = config_of(path)
    return {"digest": digest, "quantization": config.get("dtype") or config.get("torch_dtype"),
            "engine": f"Transformers {installed('transformers')}, PyTorch {installed('torch')}"}


def origin(model):
    """See base.origin. A commit never changes: if it is online, it is the same version. A folder of the user's has
    no source; its version is where it is, as deleting only removes the link."""
    path = DIR / model
    if path.is_symlink() or not (path / SOURCE).exists():
        return origin_of(None, str(path.resolve()) if path.is_symlink() else None, False, None)
    source = (path / SOURCE).read_text()
    repo, commit = source.split("@")
    return origin_of(source, commit, online(f"https://huggingface.co/api/models/{repo}/revision/{commit}"), lambda page: True)


def delete(model):
    """Removes the link to a registered folder (the user's files stay) or a downloaded model."""
    if model not in models():  # also "..": it would empty the folder above
        raise RuntimeAdapterError(f"Transformers has no model {model}")
    if model in LOADED:
        unload_others(None)
    path = DIR / model
    path.unlink() if path.is_symlink() else shutil.rmtree(path)
