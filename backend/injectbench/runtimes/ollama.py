"""Ollama native chat API."""
from injectbench.runtimes.base import RuntimeAdapterError, request


def chat(base_url, config, messages):
    """(final answer, finish reason) of config.model to messages."""
    options = {"temperature": config.temperature, "top_p": config.top_p, "top_k": config.top_k,
               "min_p": config.min_p, "seed": config.seed, "num_predict": config.max_tokens,
               "num_ctx": config.context_size, "repeat_penalty": config.repeat_penalty,
               "repeat_last_n": config.repeat_last_n, "stop": config.stop}
    payload = {"model": config.model, "messages": messages, "stream": False,
               "options": {k: v for k, v in options.items() if v is not None}}
    if config.think is not None:  # None = do not send it (models without thinking support)
        payload["think"] = config.think
    data = request("POST", base_url + "/api/chat", json=payload)
    message = data.get("message")
    if data.get("done") is not True or not isinstance(message, dict) or not isinstance(message.get("content"), str):
        raise RuntimeAdapterError(f"Incomplete/invalid chat response: {data}")
    # The reasoning of thinking models comes apart, in message["thinking"].
    return message["content"], data.get("done_reason")
