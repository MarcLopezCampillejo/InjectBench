"""Ollama native chat API and model loading."""
import os

from injectbench.runtimes.base import RuntimeAdapterError, request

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


def unload_others(keep):
    """Unload every loaded model but keep: an empty chat with keep_alive 0 frees it at once."""
    for model in request("GET", BASE_URL + "/api/ps")["models"]:
        if model["name"].removesuffix(":latest") != keep:  # /api/ps adds the tag the web leaves out
            request("POST", BASE_URL + "/api/chat", json={"model": model["name"], "messages": [], "keep_alive": 0})
