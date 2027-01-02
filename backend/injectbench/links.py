"""From the link of a model, as copied from the browser, to the engine that can run it and the name that engine takes."""
import re

from injectbench.runtimes import ollama
from injectbench.runtimes.base import RuntimeAdapterError, online, request

NAME = r"[\w.-]+"  # a user, a repo or a model
TAG = r"(:[\w.-]+)?"  # :4b, :Q8_0


def engine_for(text):
    """(engine, name it takes) of a link of Hugging Face, Ollama, ModelScope or LM Studio, a Hugging Face user/repo or
    a name of Ollama's library (qwen3:4b)."""
    text = text.strip().strip("/")
    site = re.sub(r"^(https?://)?(www\.)?", "", text)

    if link := re.match(rf"ollama\.com/(?:library/({NAME})|({NAME}/{NAME})){TAG}", site):
        in_library, of_a_user, tag = link.groups()
        return "ollama", (in_library or of_a_user) + (tag or "")

    if link := re.match(rf"lmstudio\.ai/models/{NAME}/{NAME}", site):
        return lmstudio_link(link[0])

    if link := re.match(rf"(modelscope\.(?:cn|ai))/(?:models/)?({NAME}/{NAME}){TAG}(?:.*?([^/?#=&]+\.gguf))?", site):
        return modelscope_link(*link.groups())

    huggingface = r"(?:(?:https?://)?(?:huggingface\.co|hf\.co)/)?"
    file = r"(?:/(?:blob|resolve)/[^/]+/([^?#]+\.gguf))?"
    if link := re.match(rf"{huggingface}({NAME}/{NAME}){TAG}{file}", text):
        return huggingface_link(*link.groups())

    if "/" in text:
        raise RuntimeAdapterError(f"{text} is not the link of a model in Hugging Face, Ollama, ModelScope or LM Studio")
    return "ollama", text


def lmstudio_link(site):
    """Its page names the Hugging Face repo. Asked for by catalog name, LM Studio hides where the files are, and
    lmstudio.origin and delete need it."""
    page = online(f"https://{site}")
    if page is None:
        raise RuntimeAdapterError(f"could not open {site}: try again")
    repo = re.search(rf"huggingface\.co/{NAME}/{NAME}-GGUF\b", page.text, re.I) if page else None
    if not repo:
        raise RuntimeAdapterError(f"could not find a GGUF model in {site}")
    return "lmstudio", f"https://{repo[0]}"


def modelscope_link(host, repo, quantization, file):
    """Its GGUF models, to Ollama."""
    files = request("GET", f"https://{host}/api/v1/models/{repo}/repo/files?Recursive=true")["Data"]["Files"]
    if not any(f["Path"].endswith(".gguf") for f in files):
        raise RuntimeAdapterError(f"{repo} has no .gguf weights, the only ones taken from ModelScope: try its Hugging Face link")
    return "ollama", f"{host}/{repo}" + chosen(quantization, file)


def huggingface_link(repo, quantization, file):
    """By the files it holds: GGUF goes to Ollama (LM Studio if Ollama is off), safetensors to Transformers."""
    try:
        files = [f["rfilename"] for f in request("GET", f"https://huggingface.co/api/models/{repo}")["siblings"]]
    except RuntimeAdapterError as exc:
        raise RuntimeAdapterError(f"could not read {repo} on Hugging Face: does it exist, and is it public? ({exc})") from exc

    if any(name.endswith(".gguf") for name in files):  # first: lighter than the same model in safetensors
        try:
            ollama.models()
        except RuntimeAdapterError:
            return "lmstudio", f"https://huggingface.co/{repo}" + lmstudio_quantization(quantization or file)
        return "ollama", f"hf.co/{repo}" + chosen(quantization, file)

    if any(name.endswith(".safetensors") for name in files):
        return "transformers", repo
    raise RuntimeAdapterError(f"{repo} has no .gguf or .safetensors weights, the only ones accepted (.bin and .pt can run code)")


def chosen(quantization, file):
    """What follows the repo for Ollama: the file, if the link was to one, or the quantization, :Q8_0."""
    return f":{file}" if file else quantization or ""


def lmstudio_quantization(wanted):
    """LM Studio takes no link to a file, only its quantization: @Q4_K_M."""
    if not wanted:
        return ""
    name = re.search(r"(I?Q\d\w*|B?F\d\d)(\.gguf)?$", wanted, re.I)
    if not name:
        raise RuntimeAdapterError(f"LM Studio cannot download just {wanted}: start Ollama")
    return f"@{name[1]}"
