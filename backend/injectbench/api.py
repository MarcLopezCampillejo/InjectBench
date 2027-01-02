"""The HTTP API the web and the CLI use. Each group of addresses is in its file of routes/."""
import json
from contextlib import asynccontextmanager
from threading import Thread

from fastapi import FastAPI

from injectbench import storage
from injectbench.hardware import hardware
from injectbench.jobs import worker
from injectbench.routes import experiments, models, presets, run
from injectbench.version import STARTED, VERSION, source_time


@asynccontextmanager
async def lifespan(app):
    """On start, not on import: tests can import this module without touching results/ or starting the queue."""
    storage.RESULTS.mkdir(exist_ok=True)  # out of Git: a fresh clone has no folder
    for path in storage.report_paths():
        report = json.loads(path.read_text())
        if report.get("status") == "running":  # cut by a crash or a restart: what it has is all there is
            report["status"] = "interrupted"
            storage.write_json(path, report)
    Thread(target=worker, daemon=True).start()
    yield


app = FastAPI(lifespan=lifespan)
app.include_router(run.router)
app.include_router(presets.router)
app.include_router(experiments.router)
app.include_router(models.router)
app.get("/api/hardware")(hardware)


@app.get("/api/status")
def status():
    """stale: the code changed after the API started, which runs the old one until it is restarted."""
    return {"framework": VERSION, "stale": source_time() > STARTED}
