"""Explicit live check. One HTTPS request maximum, independent of FastAPI and SQLite."""
import json
import time
from pathlib import Path
from dotenv import load_dotenv
from typing import Literal

from pydantic import BaseModel, ConfigDict

from backend.services import openrouter


class Probe(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    status: Literal["ok"]


def main():
    load_dotenv(Path(__file__).resolve().parents[1] / ".env", interpolate=False)
    key, model = openrouter.credentials("openrouter")
    if model != openrouter.QWEN:
        raise SystemExit("Se requiere OPENROUTER_MODEL=qwen/qwen4-35b-a3b para esta prueba.")
    metadata = {}
    started = time.perf_counter()
    try:
        result = openrouter.request_structured(
            'Return {"status":"ok"}', key, model, instructions="JSON only.",
            schema=Probe, name="connection_check", tokens=128, retry=False, metadata=metadata,
        )
    finally:
        metadata["latency_ms"] = round((time.perf_counter() - started) * 1000)
        metadata["valid"] = metadata.get("model") == model
        print(json.dumps(metadata, allow_nan=False))
    if not metadata["valid"]:
        raise SystemExit("El modelo devuelto no coincide con Qwen.")
    print(result.model_dump_json())


if __name__ == "__main__":
    try:
        main()
    except openrouter.InterpretationError as error:
        raise SystemExit(str(error)) from None
