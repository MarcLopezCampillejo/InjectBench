"""Answers that arrive in pieces: one JSON object per line (NDJSON)."""
import json

from fastapi.responses import StreamingResponse


def stream(messages):
    lines = (json.dumps(message) + "\n" for message in messages)
    return StreamingResponse(lines, media_type="application/x-ndjson")
