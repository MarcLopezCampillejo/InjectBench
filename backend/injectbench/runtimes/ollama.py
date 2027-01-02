"""Ollama native chat API, model loading and downloads."""
import hashlib
import json
import os

import requests

from injectbench.runtimes.base import RuntimeAdapterError, online, origin as origin_of, request

BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
KEEP_ALIVE = "30m"  # Ollama unloads an idle model after 5 min by default: keep it between runs
RUNNER = ("num_batch", "num_gpu", "main_gpu", "num_thread", "use_mmap")  # how it runs the model: a change reloads it


def runner(config):
    return {name: getattr(config, name) for name in RUNNER if getattr(config, name) is not None}


def chat(config, messages):
    """(final answer, finish reason, tokens) of config.model to messages."""
    options = {"temperature": config.temperature, "top_p": config.top_p, "top_k": config.top_k,
               "min_p": config.min_p, "typical_p": config.typical_p, "seed": config.seed,
               "num_predict": config.max_tokens, "num_ctx": config.context_size, "num_keep": config.num_keep,
               "repeat_penalty": config.repeat_penalty, "repeat_last_n": config.repeat_last_n,
               "presence_penalty": config.presence_penalty, "frequency_penalty": config.frequency_penalty,
               "stop": config.stop, **runner(config)}
    payload = {"model": config.model, "messages": messages, "stream": False, "keep_alive": KEEP_ALIVE,
               "options": {k: v for k, v in options.items() if v is not None}}
    if config.think is not None:  # None = do not send it (models without thinking support)
        payload["think"] = config.think
    data = request("POST", BASE_URL + "/api/chat", json=payload)
    message = data.get("message")
    if data.get("done") is not True or not isinstance(message, dict) or not isinstance(message.get("content"), str):
        raise RuntimeAdapterError(f"Incomplete/invalid chat response: {data}")
    # The reasoning of thinking models comes apart, in message["thinking"].
    # prompt_eval_count includes the tokens Ollama had cached: the whole input. Durations are in ns.
    tokens = {"prompt_tokens": data.get("prompt_eval_count"), "completion_tokens": data.get("eval_count"),
              "generation_seconds": data["eval_duration"] / 1e9 if data.get("eval_duration") else None}
    return message["content"], data.get("done_reason"), tokens


def models():
    """Names of the downloaded models, without the :latest Ollama adds to untagged ones."""
    return [m["name"].removesuffix(":latest") for m in request("GET", BASE_URL + "/api/tags")["models"]]


def load(config, context):
    """Load the model as chat will run it, without generating anything: an empty chat only loads it."""
    request("POST", BASE_URL + "/api/chat", json={"model": config.model, "messages": [], "keep_alive": KEEP_ALIVE,
                                                  "options": {"num_ctx": context, **runner(config)}})


def context_length(info):
    """The longest context a model was trained for, from its /api/show model_info."""
    return next((v for k, v in info.items() if k.endswith(".context_length")), None)


def max_context(model):
    return context_length(request("POST", BASE_URL + "/api/show", json={"model": model})["model_info"])


def details():
    """Each downloaded model with what the Models tab shows."""
    loaded = {m["name"] for m in request("GET", BASE_URL + "/api/ps")["models"]}
    found = []
    for m in request("GET", BASE_URL + "/api/tags")["models"]:
        show = request("POST", BASE_URL + "/api/show", json={"model": m["name"]})
        found.append({"name": m["name"].removesuffix(":latest"), "size": m["size"], "family": m["details"].get("family"),
                      "parameters": m["details"].get("parameter_size"), "quantization": m["details"].get("quantization_level"),
                      "context": context_length(show.get("model_info", {})), "capabilities": show.get("capabilities", []),
                      "loaded": m["name"] in loaded})
    return found


def pull(model):
    """Downloads model (its library name or host/user/repo:quant, as hf.co), yielding (bytes done, bytes in all) of all its
    layers as they arrive. Errors come inside the stream, with HTTP 200. Closing it stops the download; pulling
    again resumes it."""
    layers = {}
    try:
        with requests.post(BASE_URL + "/api/pull", json={"model": model}, stream=True, timeout=600) as response:
            for line in response.iter_lines():
                data = json.loads(line)
                if "error" in data:
                    raise RuntimeAdapterError(data["error"])
                if "digest" in data:
                    layers[data["digest"]] = (data.get("completed", 0), data.get("total", 0))
                    yield sum(done for done, _ in layers.values()), sum(total for _, total in layers.values())
    except requests.RequestException as exc:
        raise RuntimeAdapterError(f"Download of {model} failed: {exc}") from exc


def tag(model):
    """What /api/tags says of a downloaded model."""
    found = next((m for m in request("GET", BASE_URL + "/api/tags")["models"] if m["name"].removesuffix(":latest") == model), None)
    if found is None:
        raise RuntimeAdapterError(f"Ollama has no model {model}")
    return found


def version(model):
    """Which model answers under this name, and the engine running it: a name can be downloaded again as another."""
    found = tag(model)
    return {"digest": found["digest"], "quantization": found["details"].get("quantization_level"),
            "engine": "Ollama " + request("GET", BASE_URL + "/api/version")["version"]}


def origin(model):
    """See base.origin. The digest of a model is the sha256 of its manifest, in the library, Hugging Face and ModelScope."""
    digest = tag(model)["digest"]
    name, _, label = model.partition(":")
    host, name = name.split("/", 1) if name.count("/") == 2 else \
        ("registry.ollama.ai", name if "/" in name else f"library/{name}")
    page = online(f"https://{host}/v2/{name}/manifests/{label or 'latest'}",
                  # ModelScope gives Ollama another manifest than to the rest; Ollama's library rejects this agent
                  headers={"User-Agent": "ollama/"} if host.startswith("modelscope.") else {})
    return origin_of(model, digest, page, lambda page: hashlib.sha256(page.content).hexdigest() == digest)


def create(name, path):
    """Imports a GGUF file as model name: it goes to Ollama as a blob named by its sha256, then /api/create makes
    the model of it. Ollama keeps its own copy. (Safetensors it would convert with MLX, missing on Linux: Transformers
    runs those.)"""
    with open(path, "rb") as f:
        digest = "sha256:" + hashlib.file_digest(f, "sha256").hexdigest()
        f.seek(0)
        try:
            requests.post(f"{BASE_URL}/api/blobs/{digest}", data=f, timeout=600).raise_for_status()
        except requests.RequestException as exc:
            raise RuntimeAdapterError(f"Could not send {path.name} to Ollama: {exc}") from exc
    request("POST", BASE_URL + "/api/create", json={"model": name, "files": {path.name: digest}, "stream": False})


def delete(model):
    """Ollama answers an empty body: not base.request, which expects JSON."""
    try:
        requests.delete(BASE_URL + "/api/delete", json={"model": model}, timeout=60).raise_for_status()
    except requests.RequestException as exc:
        raise RuntimeAdapterError(f"Could not delete {model}: {exc}") from exc


def on_gpu(model):
    """Share of model's memory on the GPU once loaded: what did not fit there runs on the CPU, much slower.
    None if it is not loaded."""
    for loaded in request("GET", BASE_URL + "/api/ps")["models"]:
        if loaded["name"].removesuffix(":latest") == model and loaded["size"]:
            return loaded["size_vram"] / loaded["size"]
    return None


def unload_others(keep):
    """Unload every loaded model but keep: an empty chat with keep_alive 0 frees it at once."""
    for model in request("GET", BASE_URL + "/api/ps")["models"]:
        if model["name"].removesuffix(":latest") != keep:  # /api/ps adds the tag the web leaves out
            request("POST", BASE_URL + "/api/chat", json={"model": model["name"], "messages": [], "keep_alive": 0})
