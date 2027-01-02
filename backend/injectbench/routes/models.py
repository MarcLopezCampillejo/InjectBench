"""The models of each engine: listing, loading, downloading, importing and deleting them."""
import subprocess
from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from injectbench import model_files
from injectbench.engine import RUNTIMES
from injectbench.form import AttackRequest, Runtime
from injectbench.jobs import busy
from injectbench.links import engine_for
from injectbench.preparation import load_model
from injectbench.routes.stream import stream
from injectbench.runtimes import huggingface, lmstudio, ollama
from injectbench.runtimes.base import RuntimeAdapterError
from injectbench.storage import deleted_models, set_deleted

router = APIRouter()


class Model(BaseModel):
    runtime: Runtime
    model: str


# ---------------------------------------------------------------- Listing and loading


@router.get("/api/models")
def installed_models():
    """The chat models downloaded in each engine; null if the engine does not answer."""
    # shortcut: request's 600 s timeout; an engine that hangs (not one that is off) stalls this, lower it if it happens.
    found = {}
    for name, engine in RUNTIMES.items():
        try:
            found[name] = engine.models()
        except RuntimeAdapterError:
            found[name] = None
    if found["lmstudio"]:  # LM Studio lists its embedding models too: they cannot chat
        found["lmstudio"] = [m["key"] for m in found["lmstudio"] if m["type"] == "llm"]
    return found


@router.get("/api/models/details")
def model_details():
    """Every downloaded chat model of each engine with its size, parameters, quantization, context, capabilities
    and whether it is loaded; null if the engine does not answer."""
    found = {}
    for name, engine in RUNTIMES.items():
        try:
            found[name] = engine.details()
        except RuntimeAdapterError:
            found[name] = None
    return found


@router.post("/api/models/load")
def load_now(body: Model):
    """Loads a model alone in memory, with the engine's default options. Run loads it again if its cases need
    another context or the form sets other options."""
    if busy():
        raise HTTPException(409, "An experiment is waiting or running: loading another model would unload its own")
    defaults = AttackRequest.model_construct(runtime=body.runtime, model=body.model)
    try:
        return {"on_gpu": load_model(defaults, 4096)}
    except RuntimeAdapterError as exc:
        raise HTTPException(400, str(exc))


# ---------------------------------------------------------------- Downloading


class Pull(BaseModel):
    model: str = Field(min_length=1)


@router.post("/api/models/pull")
def pull_model(body: Pull):
    """Downloads a model in the engine that can run it. Closing the page stops an Ollama download (pulling again
    resumes it), not one of LM Studio.

    NDJSON: {runtime} first, {done, total} (bytes) as it goes, then {"ready": true} or {"error"}."""
    def messages():
        try:
            runtime, name = engine_for(body.model)
            yield from download(runtime, name)
            yield {"ready": True}
        except RuntimeAdapterError as exc:
            yield {"error": str(exc)}

    return stream(messages())


def download(runtime, name):
    yield {"runtime": runtime}
    for done, total in RUNTIMES[runtime].pull(name):
        yield {"done": done, "total": total}


@router.get("/api/models/deleted")
def deleted():
    """What is kept of each model deleted here, newest first: a few bytes, to know it and download it again."""
    return deleted_models()


@router.delete("/api/models/deleted/{runtime}/{model:path}")
def forget_model(runtime: str, model: str):
    set_deleted(runtime, model)


@router.post("/api/models/restore")
def restore_model(body: Model):
    """Downloads a deleted model again, as pull_model. changed: it is not the version that was deleted, so its
    answers may differ from those of the saved experiments."""
    records = [d for d in deleted_models() if (d["runtime"], d["name"]) == (body.runtime, body.model)]
    if not records or not records[0]["source"]:
        raise HTTPException(404, f"{body.model} has nowhere to be downloaded from")
    record = records[0]

    def messages():
        try:
            yield from download(body.runtime, record["source"])
            changed = RUNTIMES[body.runtime].origin(body.model)["version"] != record["version"]
            set_deleted(body.runtime, body.model)
            yield {"ready": True, "changed": changed}
        except RuntimeAdapterError as exc:
            yield {"error": str(exc)}

    return stream(messages())


# ---------------------------------------------------------------- Importing from this PC


@router.post("/api/models/pick")
def pick_path(folder: bool = False):
    """Opens the system's file (or folder) dialog on this PC and returns the path chosen, null if cancelled: a
    browser never tells a page the real path of what is picked in it."""
    what = "--directory" if folder else "--file-filter=GGUF | *.gguf"
    try:
        picked = subprocess.run(["zenity", "--file-selection", what], capture_output=True, text=True)
    except OSError:
        raise HTTPException(501, "zenity is not installed: type the path instead")
    if picked.returncode and "display" in picked.stderr:  # cancelling also exits with 1
        raise HTTPException(501, "The API has no desktop to open the dialog on: type the path instead")
    return {"path": picked.stdout.removesuffix("\n") or None}


@router.get("/api/models/inspect")
def inspect_model(path: str):
    """What a model file or Hugging Face folder on this PC holds, before importing it."""
    try:
        found = model_files.inspect(path)
    except (ValueError, OSError) as exc:
        raise HTTPException(400, str(exc))
    return {**found, "files": [file.name for file in found["files"]]}


class Import(BaseModel):
    path: str
    runtime: Runtime
    name: str = Field(min_length=1)


@router.post("/api/models/import")
def import_model(body: Import):
    """A GGUF into Ollama or LM Studio (they run only GGUF); a Hugging Face folder or LoRA adapter into Transformers,
    used where it is."""
    name = body.name.strip()
    try:
        found = model_files.inspect(body.path)
        is_gguf = found["format"] == "gguf"
        if is_gguf == (body.runtime == "transformers"):
            raise ValueError("GGUF files go to Ollama or LM Studio; Hugging Face folders and LoRA adapters to Transformers")
        if body.runtime == "ollama":
            ollama.create(name, found["files"][0])
        elif body.runtime == "lmstudio":
            lmstudio.import_file(found["files"][0], name)
        else:
            huggingface.register(body.path, name)
    except (ValueError, OSError, RuntimeAdapterError) as exc:
        raise HTTPException(400, str(exc))


# ---------------------------------------------------------------- Deleting


@router.get("/api/models/origin/{runtime}/{model:path}")
def model_origin(runtime: Runtime, model: str):
    """Whether a model could be downloaded again (base.origin): asked before deleting it."""
    try:
        return RUNTIMES[runtime].origin(model)
    except RuntimeAdapterError as exc:
        raise HTTPException(400, str(exc))


@router.delete("/api/models/{runtime}/{model:path}")
def delete_model(runtime: Runtime, model: str):
    """Deletes a model from its engine and the disk (a folder registered in Transformers only loses its link).
    Saved experiments keep their answers, and deleted_models what it takes to download it again."""
    engine = RUNTIMES[runtime]
    try:
        origin = engine.origin(model)
        details = {m["name"]: m for m in engine.details()}.get(model, {})
        engine.delete(model)
    except (RuntimeAdapterError, OSError) as exc:
        raise HTTPException(400, str(exc))
    set_deleted(runtime, model, {
        "runtime": runtime,
        "name": model,
        "size": details.get("size"),
        "quantization": details.get("quantization"),
        "deleted": datetime.now().strftime("%d/%m/%Y %H:%M"),
        **origin,
    })
