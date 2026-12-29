"""Start Ollama, LM Studio and the API with the backend venv, from any folder: python backend/serve.py"""
import os
import subprocess
from pathlib import Path

BACKEND = Path(__file__).resolve().parent
FRONTEND = BACKEND.parent / "frontend"
PYTHON = str(BACKEND / ".venv/bin/python")


def install(manifest, stamp, command):
    """Runs command if manifest changed after stamp (a pull that added a dependency): node_modules/ and .venv/ are
    out of Git, so a pull never brings what they hold."""
    if not stamp.exists() or manifest.stat().st_mtime > stamp.stat().st_mtime:
        subprocess.run(command, cwd=manifest.parent, check=True)
        stamp.touch()


install(BACKEND / "requirements.txt", BACKEND / ".venv/.installed", [PYTHON, "-m", "pip", "install", "-q", "-r", "requirements.txt"])
install(FRONTEND / "package-lock.json", FRONTEND / "node_modules/.package-lock.json", ["npm", "install"])
os.chdir(BACKEND)  # uvicorn finds the injectbench package from here
subprocess.run(["./motores.sh"])  # starts each engine only if it is not running yet; they outlive the API
# exec replaces this process with uvicorn: Ctrl+C stops it cleanly.
# No --reload: a restart would cut the experiment running and forget the queue. Restart by hand after a change;
# the web warns when the code changed (/api/status).
os.execv(PYTHON, [PYTHON, "-m", "uvicorn", "injectbench.api:app", "--port", "8000"])
