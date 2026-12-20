"""Start Ollama, LM Studio and the API with the backend venv, from any folder: python backend/serve.py"""
import os
import subprocess
from pathlib import Path

BACKEND = Path(__file__).resolve().parent
PYTHON = str(BACKEND / ".venv/bin/python")

os.chdir(BACKEND)  # uvicorn finds the injectbench package from here
subprocess.run(["./motores.sh"])  # starts each engine only if it is not running yet; they outlive the API
# exec replaces this process with uvicorn: Ctrl+C stops it cleanly.
# No --reload: a restart would cut the experiment running and forget the queue. Restart by hand after a change.
os.execv(PYTHON, [PYTHON, "-m", "uvicorn", "injectbench.api:app", "--port", "8000"])
