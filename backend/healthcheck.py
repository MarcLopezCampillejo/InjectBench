"""Check that the backend and the models offered by the web are ready: python backend/healthcheck.py

Exits with 1 if anything the web needs is missing. Standard library only: no venv needed.
"""
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

BACKEND = Path(__file__).resolve().parent
API = os.getenv("INJECTBENCH_API", "http://127.0.0.1:8000")
OLLAMA = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")  # same defaults as runtimes/ollama.py and lmstudio.py
LMSTUDIO = os.getenv("LMSTUDIO_BASE_URL", "http://127.0.0.1:1234")
failures = 0


def report(ok, what, detail=""):
    global failures
    failures += not ok
    print(f"[{'OK' if ok else 'FAIL'}] {what}" + (f": {detail}" if detail else ""))


def get_json(url):
    with urllib.request.urlopen(url, timeout=5) as response:
        return json.load(response)


def web_models(key):
    """The model list the web offers for a runtime (its key in `models`), read from App.tsx so it is never copied by hand."""
    app = (BACKEND.parent / "frontend/src/App.tsx").read_text(encoding="utf-8")
    return re.findall(r"'([^']+)'", re.search(rf"{key}: \[(.*?)\]", app).group(1))


def check_runtime(name, url, list_models, runtime):
    try:
        available = list_models(url)
    except OSError as exc:
        report(False, f"{name} ({url})", f"no responde ({exc})")
        return
    report(True, f"{name} ({url})", f"{len(available)} modelos descargados")
    for model in web_models(runtime):
        found = model.removesuffix(":latest") in available
        report(found, f"  {model}", "" if found else "no descargado")


print("== Backend")
try:
    get_json(API + "/openapi.json")
    report(True, f"API ({API})")
except OSError as exc:
    report(False, f"API ({API})", f"no responde ({exc}); arráncala con python backend/serve.py")
catalog = BACKEND / "data/unified/testcases.db"
report(catalog.exists(), "catálogo de casos", str(catalog))
verifier = BACKEND / "models/verifier"
# Optional: without it the rules judge alone.
print(f"[{'OK' if verifier.exists() else 'INFO'}] verificador: "
      + (str(verifier) if verifier.exists() else "no está, solo juzgan las reglas"))

print("\n== Modelos")
# Ollama names a model without a tag as name:latest.
check_runtime("Ollama", OLLAMA, lambda url: {m["name"].removesuffix(":latest")
                                             for m in get_json(url + "/api/tags")["models"]}, "Ollama")
# LM Studio ships an embeddings model that cannot chat: it is not counted.
check_runtime("LM Studio", LMSTUDIO, lambda url: {m["id"] for m in get_json(url + "/api/v0/models")["data"]
                                                  if m.get("type") != "embeddings"}, "'LM Studio'")

sys.exit(1 if failures else 0)
