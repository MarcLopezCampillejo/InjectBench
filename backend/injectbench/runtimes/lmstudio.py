"""LM Studio: native chat endpoint (OpenAI format) and its model load/unload endpoints."""
from injectbench.runtimes.base import RuntimeAdapterError, request

THINK_END = "</think>"


def chat(base_url, config, messages):
    """(final answer, finish reason) of config.model to messages."""
    if config.think is not None:
        raise ValueError("LM Studio: configure reasoning in the loaded model; think must be null")
    ensure_context(base_url, config.model, config.context_size)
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
               "repeat_penalty": config.repeat_penalty, "stop": config.stop}
    # v0 accepts exactly this messages array; v1 /chat changes its contract.
    data = request("POST", base_url + "/api/v0/chat/completions", json={
        "model": config.model, "messages": messages, "stream": False,
        **{k: v for k, v in options.items() if v is not None}})
    choices = data.get("choices")
    message = choices[0].get("message") if isinstance(choices, list) and choices and isinstance(choices[0], dict) else None
    if not isinstance(message, dict) or not isinstance(message.get("content"), (str, type(None))):
        raise RuntimeAdapterError(f"Incomplete/invalid chat response: {data}")
    return final_answer(message), choices[0].get("finish_reason")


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


def ensure_context(base_url, model_key, context):
    """LM Studio fixes the context when it loads a model: reload it if it was loaded with less."""
    model = next((m for m in request("GET", base_url + "/api/v1/models")["models"] if m["key"] == model_key), None)
    if model is None:
        return  # the chat request reports the unknown model
    context = min(context, model["max_context_length"])
    instances = model["loaded_instances"]
    if instances and all(i["config"]["context_length"] >= context for i in instances):
        return
    # Unload first: loading again would add a second copy (model:2) in memory.
    for instance in instances:
        request("POST", base_url + "/api/v1/models/unload", json={"instance_id": instance["id"]})
    # parallel 1: the engine runs the cases one by one, and every slot costs GPU memory.
    body = {"model": model_key, "context_length": context, "parallel": 1}
    try:
        request("POST", base_url + "/api/v1/models/load", json=body)
    except RuntimeAdapterError:
        # No room on the GPU for this context: keep its KV cache in RAM (slower, but it loads).
        request("POST", base_url + "/api/v1/models/load", json={**body, "offload_kv_cache_to_gpu": False})
