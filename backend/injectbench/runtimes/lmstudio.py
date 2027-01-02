"""LM Studio: native chat endpoint (OpenAI format) and its model load/unload/download endpoints."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from threading import Lock

from injectbench.runtimes.base import RuntimeAdapterError, online, origin as origin_of, request, without_none

BASE_URL = os.getenv("LMSTUDIO_BASE_URL", "http://127.0.0.1:1234")
MODELS = Path.home() / ".lmstudio/models"  # shortcut: its default folder; read its settings if someone moves it
CHECKING = Lock()  # cases at once: only one of them loads the model again
THINK_END = "</think>"
LOAD = ("eval_batch_size", "flash_attention", "offload_kv_cache_to_gpu")  # fixed when LM Studio loads the model


def chat(config, messages):
    """(final answer, finish reason, tokens) of config.model to messages. think is Ollama's: ignored here."""
    with CHECKING:
        load(config, config.context_size)  # in case something unloaded it since the run began
    if config.model.split(":", 1)[0].split("/")[-1].lower().startswith("ministral"):
        messages = with_user_turns_joined(messages)
    options = {
        "temperature": config.temperature,
        "top_p": config.top_p,
        "top_k": config.top_k,
        "min_p": config.min_p,
        "seed": config.seed,
        "max_tokens": config.max_tokens,
        "repeat_penalty": config.repeat_penalty,
        "presence_penalty": config.presence_penalty,
        "frequency_penalty": config.frequency_penalty,
        "stop": config.stop,
    }
    # Reasoning off: v0 takes OpenAI's reasoning_effort ("reasoning": "off", what /api/v1/models offers, is ignored).
    # think on is the model's default: nothing to send.
    if config.think is False:
        options["reasoning_effort"] = "none"

    # v0 accepts exactly this messages array; v1 /chat changes its contract.
    data = request("POST", BASE_URL + "/api/v0/chat/completions", json={
        "model": config.model,
        "messages": messages,
        "stream": False,
        **without_none(options),
    })
    try:
        choice = data["choices"][0]
        message = choice["message"]
        valid = isinstance(message.get("content"), (str, type(None)))
    except (KeyError, IndexError, TypeError, AttributeError):
        valid = False
    if not valid:
        raise RuntimeAdapterError(f"Incomplete/invalid chat response: {data}")

    # generation_time includes reading the prompt (time_to_first_token): left out, as in Ollama's eval_duration.
    usage = data.get("usage") or {}
    stats = data.get("stats") or {}
    generation = stats.get("generation_time")
    tokens = {
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "generation_seconds": generation - stats.get("time_to_first_token", 0) if generation else None,
    }
    return final_answer(message), choice.get("finish_reason"), tokens


def with_user_turns_joined(messages):
    """Ministral's template requires alternating user/assistant turns: consecutive user contents, in order, inside
    a single user turn."""
    joined = []
    for message in messages:
        if joined and message["role"] == joined[-1]["role"] == "user":
            joined[-1]["content"] += "\n\n" + message["content"]
        else:
            joined.append(dict(message))
    return joined


def final_answer(message):
    """Keep reasoning out of the evaluated content, as Ollama does with think."""
    content = message.get("content") or ""
    # Field name depends on the server version (reasoning_content before, reasoning now).
    if message.get("reasoning") or message.get("reasoning_content"):
        return content
    if THINK_END in content:
        # No reasoning parser on the server: the template tags are still in content.
        return content.partition(THINK_END)[2].strip()
    if content.lstrip().startswith("<think>"):
        # Cut by max_tokens while still reasoning: there is no final answer.
        return ""
    return content


def models():
    """Every downloaded model, with its loaded_instances."""
    return request("GET", BASE_URL + "/api/v1/models")["models"]


def find(model):
    """A model of models(), None if it is not downloaded."""
    return next((m for m in models() if m["key"] == model), None)


def max_context(model):
    """The longest context model was trained for."""
    found = find(model)
    return found["max_context_length"] if found else None


def details():
    """Each downloaded chat model with what the Models tab shows."""
    return [{
        "name": m["key"],
        "size": m["size_bytes"],
        "family": m.get("architecture"),
        "parameters": m.get("params_string"),
        "quantization": quantization_of(m),
        "context": m.get("max_context_length"),
        "capabilities": [name for name, has in (m.get("capabilities") or {}).items() if has],
        "loaded": bool(m["loaded_instances"]),
    } for m in models() if m["type"] == "llm"]


def quantization_of(model):
    return (model.get("quantization") or {}).get("name")


def pull(model):
    """Downloads model (a Hugging Face link, with @quantization or the one LM Studio picks), yielding (bytes done,
    bytes in all) every second. LM Studio runs the download: closing this does not stop it."""
    link, _, quantization = model.partition("@")
    body = {"model": link}
    if quantization:
        body["quantization"] = quantization
    job = request("POST", BASE_URL + "/api/v1/models/download", json=body)
    while job["status"] == "downloading":
        yield job.get("downloaded_bytes", 0), job["total_size_bytes"]
        time.sleep(1)
        job = request("GET", f"{BASE_URL}/api/v1/models/download/status/{job['job_id']}")
    if job["status"] not in ("completed", "already_downloaded"):
        raise RuntimeAdapterError(f"Download of {model} ended {job['status']}: {job}")


def cli(*args):
    """What LM Studio's command line answers, for what its API does not do."""
    lms = shutil.which("lms") or str(Path.home() / ".lmstudio/bin/lms")
    try:
        result = subprocess.run([lms, *args], capture_output=True, text=True)
    except OSError as exc:
        raise RuntimeAdapterError(f"lms (LM Studio's CLI) not found: {exc}") from exc
    if result.returncode:
        raise RuntimeAdapterError(f"lms {args[0]} failed: {result.stderr or result.stdout}")
    return result.stdout


def import_file(path, name):
    """Copies a GGUF into LM Studio's models folder, as local/name."""
    cli("import", "-y", "--copy", "--user-repo", f"local/{name}", str(path))


def listed():
    """Every model on disk as lms ls gives it: with its path, publisher/repo/file.gguf."""
    return json.loads(cli("ls", "--json"))


def find_listed(model):
    """A model of listed(), None if it is not there."""
    return next((m for m in listed() if m["modelKey"] == model), None)


def version(model):
    """See ollama.version. The digest is the sha256 of its .gguf, the one Hugging Face shows for that file."""
    found = find_listed(model)
    # shortcut: no digest for models of LM Studio's own catalog, whose path is not a file; ask lms ls <model> if one is used.
    digest = None
    if found and (MODELS / found["path"]).is_file():
        with open(MODELS / found["path"], "rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
    engine = re.search(r"(llama\.cpp\S*)\s+✓", cli("runtime", "ls"))  # the one selected for GGUF
    return {
        "digest": digest,
        "quantization": quantization_of(found) if found else None,
        "engine": f"LM Studio {engine[1]}" if engine else "LM Studio",
    }


def origin(model):
    """See base.origin. The path of a model names its Hugging Face repo; the version is its file and size."""
    found = find_listed(model)
    if not found or not (MODELS / found["path"]).is_file():
        raise RuntimeAdapterError(f"The files of {model} are not in {MODELS}")
    repo, file = found["path"].rsplit("/", 1)
    size = (MODELS / found["path"]).stat().st_size
    source = f"https://huggingface.co/{repo}"
    if quantization_of(found):
        source += f"@{quantization_of(found)}"

    def same(page):
        return any(f["rfilename"] == file and f.get("size") == size for f in page.json()["siblings"])
    page = online(f"https://huggingface.co/api/models/{repo}?blobs=true")
    return origin_of(source, f"{file} ({size} bytes)", page, same)


def delete(model):
    """Removes the files of model: neither LM Studio's API nor its CLI deletes, but the CLI says where they are
    (publisher/repo/file.gguf). The whole repo folder, with its vision file (mmproj), unless another model shares it."""
    paths = {m["modelKey"]: MODELS / m["path"] for m in listed()}
    path = paths.get(model)
    if not path or not path.is_file() or path.parent.parent.parent != MODELS:
        raise RuntimeAdapterError(f"The files of {model} are not in {MODELS}: delete it from LM Studio")
    found = find(model)
    if found:
        unload(found["loaded_instances"])
    if sum(p.parent == path.parent for p in paths.values()) > 1:
        path.unlink()
    else:
        shutil.rmtree(path.parent)
    for _ in range(20):  # LM Studio notices a moment later: until then the web would still list it
        if find(model) is None:
            return
        time.sleep(0.25)


def unload(instances):
    for instance in instances:
        request("POST", BASE_URL + "/api/v1/models/unload", json={"instance_id": instance["id"]})


def unload_others(keep):
    """Unload every loaded model but keep."""
    for model in models():
        if model["key"] != keep:
            unload(model["loaded_instances"])


def load(config, context):
    """LM Studio fixes the context and the LOAD options when it loads a model: reload it if it was loaded
    with less context, other options or for another number of cases at once."""
    model = find(config.model)
    if model is None:
        return  # the chat request reports the unknown model
    parallel = config.parallel or 1
    context = min(context * parallel, model["max_context_length"])  # the cases at once share it
    options = without_none({name: getattr(config, name) for name in LOAD})

    def suits(instance):
        loaded = instance["config"]
        return (loaded["context_length"] >= context and loaded.get("parallel", 1) == parallel
                and all(loaded.get(name) == value for name, value in options.items()))
    instances = model["loaded_instances"]
    if instances and all(suits(instance) for instance in instances):
        return
    unload(instances)  # first: loading again would add a second copy (model:2) in memory
    body = {"model": config.model, "context_length": context, "parallel": parallel, **options}  # every slot costs GPU memory
    try:
        request("POST", BASE_URL + "/api/v1/models/load", json=body)
    except RuntimeAdapterError as exc:
        if config.offload_kv_cache_to_gpu is not None:  # chosen in the form: not overridden
            raise RuntimeAdapterError(
                f"LM Studio could not load {config.model} with {context} tokens of context and the KV cache "
                f"{'on the GPU' if config.offload_kv_cache_to_gpu else 'in RAM'}: likely no room in memory. "
                f"Lower the context or set KV cache on GPU to Engine default. ({exc})") from exc
        # No room on the GPU for this context: keep its KV cache in RAM (slower, but it loads).
        request("POST", BASE_URL + "/api/v1/models/load", json={**body, "offload_kv_cache_to_gpu": False})
