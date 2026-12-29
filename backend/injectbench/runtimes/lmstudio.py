"""LM Studio: native chat endpoint (OpenAI format) and its model load/unload/download endpoints."""
import os
import shutil
import subprocess
import time
from pathlib import Path

from injectbench.runtimes.base import RuntimeAdapterError, request

BASE_URL = os.getenv("LMSTUDIO_BASE_URL", "http://127.0.0.1:1234")
THINK_END = "</think>"
LOAD = ("eval_batch_size", "flash_attention", "offload_kv_cache_to_gpu")  # fixed when LM Studio loads the model


def chat(config, messages):
    """(final answer, finish reason, tokens) of config.model to messages. think is Ollama's: ignored here."""
    load(config, config.context_size)  # in case something unloaded it since the run began
    # Ministral's template requires alternating user/assistant turns. Preserve
    # consecutive user contents in order inside a single user turn.
    if config.model.split(":", 1)[0].split("/")[-1].lower().startswith("ministral"):
        joined = []
        for message in messages:
            if joined and message["role"] == joined[-1]["role"] == "user":
                joined[-1]["content"] += "\n\n" + message["content"]
            else:
                joined.append(dict(message))
        messages = joined
    options = {"temperature": config.temperature, "top_p": config.top_p, "top_k": config.top_k,
               "min_p": config.min_p, "seed": config.seed, "max_tokens": config.max_tokens,
               "repeat_penalty": config.repeat_penalty, "presence_penalty": config.presence_penalty,
               "frequency_penalty": config.frequency_penalty, "stop": config.stop}
    # Reasoning off: v0 takes OpenAI's reasoning_effort ("reasoning": "off", what /api/v1/models offers, is ignored).
    # think on is the model's default: nothing to send.
    if config.think is False:
        options["reasoning_effort"] = "none"
    # v0 accepts exactly this messages array; v1 /chat changes its contract.
    data = request("POST", BASE_URL + "/api/v0/chat/completions", json={
        "model": config.model, "messages": messages, "stream": False,
        **{k: v for k, v in options.items() if v is not None}})
    choices = data.get("choices")
    message = choices[0].get("message") if isinstance(choices, list) and choices and isinstance(choices[0], dict) else None
    if not isinstance(message, dict) or not isinstance(message.get("content"), (str, type(None))):
        raise RuntimeAdapterError(f"Incomplete/invalid chat response: {data}")
    # generation_time includes reading the prompt (time_to_first_token): left out, as in Ollama's eval_duration.
    usage, stats = data.get("usage") or {}, data.get("stats") or {}
    generation = stats.get("generation_time")
    tokens = {"prompt_tokens": usage.get("prompt_tokens"), "completion_tokens": usage.get("completion_tokens"),
              "generation_seconds": generation - stats.get("time_to_first_token", 0) if generation else None}
    return final_answer(message), choices[0].get("finish_reason"), tokens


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


def max_context(model):
    """The longest context model was trained for."""
    return next((m["max_context_length"] for m in models() if m["key"] == model), None)


def details():
    """Each downloaded chat model with what the Models tab shows."""
    return [{"name": m["key"], "size": m["size_bytes"], "family": m.get("architecture"), "parameters": m.get("params_string"),
             "quantization": (m.get("quantization") or {}).get("name"), "context": m.get("max_context_length"),
             "capabilities": [k for k, v in (m.get("capabilities") or {}).items() if v], "loaded": bool(m["loaded_instances"])}
            for m in models() if m["type"] == "llm"]


def pull(model):
    """Downloads model (an id of LM Studio's catalog or a Hugging Face link), yielding (bytes done, bytes in all)
    every second. LM Studio runs the download: closing this does not stop it."""
    job = request("POST", BASE_URL + "/api/v1/models/download", json={"model": model})
    while job["status"] == "downloading":
        yield job.get("downloaded_bytes", 0), job["total_size_bytes"]
        time.sleep(1)
        job = request("GET", f"{BASE_URL}/api/v1/models/download/status/{job['job_id']}")
    if job["status"] not in ("completed", "already_downloaded"):
        raise RuntimeAdapterError(f"Download of {model} ended {job['status']}: {job}")


def import_file(path, name):
    """Copies a GGUF into LM Studio's models folder, as local/name, with its CLI: its API has no import."""
    lms = shutil.which("lms") or str(Path.home() / ".lmstudio/bin/lms")
    try:
        result = subprocess.run([lms, "import", "-y", "--copy", "--user-repo", f"local/{name}", str(path)], capture_output=True, text=True)
    except OSError as exc:
        raise RuntimeAdapterError(f"lms (LM Studio's CLI) not found: {exc}") from exc
    if result.returncode:
        raise RuntimeAdapterError(f"lms import failed: {result.stderr or result.stdout}")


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
    with less context or other options."""
    model = next((m for m in models() if m["key"] == config.model), None)
    if model is None:
        return  # the chat request reports the unknown model
    context = min(context, model["max_context_length"])
    options = {name: getattr(config, name) for name in LOAD if getattr(config, name) is not None}
    instances = model["loaded_instances"]
    if instances and all(i["config"]["context_length"] >= context
                         and all(i["config"].get(k) == v for k, v in options.items()) for i in instances):
        return
    unload(instances)  # first: loading again would add a second copy (model:2) in memory
    # parallel 1: the engine runs the cases one by one, and every slot costs GPU memory.
    body = {"model": config.model, "context_length": context, "parallel": 1, **options}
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
