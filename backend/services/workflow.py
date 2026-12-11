import json
import logging
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path
from threading import Lock
from uuid import uuid4

from explicame import render
from explicame.config import ENGINE_DIR, ROOT, TEMPLATE
from explicame.problem import parse_problem
from explicame.script import build_script
from explicame.solver import solve
from explicame.video_input import SHOT_PLAN, build_job

from backend.schemas.projects import Action

logger = logging.getLogger(__name__)
media_lock = Lock()


class WorkflowError(Exception):
    pass


def prepare(store, project_id, row, job):
    store.progress(project_id, 0)
    try:
        problem = parse_problem(row["prompt"])
    except ValueError:
        raise WorkflowError(
            "Por ahora puedo explicar el tiro parabólico. Incluye una velocidad inicial "
            "(por ejemplo, 20 m/s) y un ángulo (por ejemplo, 40°) sobre la horizontal."
        ) from None
    store.progress(project_id, 1)
    try:
        solution = solve(problem)
        script = build_script(solution)
    except (ValueError, ArithmeticError):
        raise WorkflowError("Revisa la velocidad, el ángulo, la altura de lanzamiento y el valor de la gravedad.") from None
    if solution["results"]["range"] <= 0:
        raise WorkflowError("La distancia calculada es demasiado pequeña para mostrarla en el video.")
    store.progress(project_id, 2)
    build_job(job, row["prompt"], solution, script, TEMPLATE)
    store.prepared(project_id, {
        "launch": f"{problem.v0:g} m/s a {problem.angle_deg:g}°",
        "script": script["text"],
        "results": {key: solution["results"][key] for key in ("t_flight", "h_max", "range")},
        "scenes": [description for _, description in SHOT_PLAN],
    })


def checked(command, log, *, env=None, timeout=60):
    subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, env=env, check=True, timeout=timeout)


def inspect_video(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration",
         "-of", "json", str(path)], capture_output=True, check=True, text=True, timeout=15,
    )
    probe = json.loads(result.stdout)
    streams = {stream["codec_type"]: stream for stream in probe["streams"]}
    seconds = float(probe["format"]["duration"])
    if not math.isfinite(seconds) or seconds <= 0 or not {"audio", "video"} <= streams.keys():
        raise WorkflowError("El archivo generado quedó incompleto. Vuelve a producir el video.")
    return seconds, streams["video"]["width"], streams["video"]["height"]


def prepare_voice(job, log):
    if sys.platform != "win32" or not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise WorkflowError("La narración de ensayo requiere la voz en español de Windows y las herramientas locales de video.")
    checked(
        [sys.executable, "-c", "from pathlib import Path; from explicame.voice_rehearsal import synthesize; "
         "import sys; synthesize(Path(sys.argv[1]))", str(job)],
        log, timeout=120,
    )
    if not (job / "voz" / "voz.wav").is_file():
        raise WorkflowError("No se pudo guardar la narración de ensayo.")


def produce_video(job, folder, settings, log):
    if not (ENGINE_DIR / "scripts" / "render.mjs").is_file() or not shutil.which("node"):
        raise WorkflowError("Falta configurar el motor local de video. Puedes volver a intentarlo después de configurarlo.")
    if not (job / "voz" / "voz.wav").is_file():
        raise WorkflowError("No se encontró la narración aprobada. Crea un proyecto para prepararla de nuevo.")
    env = dict(os.environ)
    env["NODE_PATH"] = os.pathsep.join(filter(None, [str(ROOT / "jobs" / "node_modules"), env.get("NODE_PATH")]))
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    preload = ROOT / "backend" / "services" / "local-render.cjs"

    def run_renderer(*args, timeout):
        node, *command = render.engine_cmd(job, *args)
        checked([node, "--require", str(preload), *command], log, env=env, timeout=timeout)

    run_renderer("comprobar", timeout=90)
    source = job / "resultados" / "video-previa.mp4"
    source.unlink(missing_ok=True)
    run_renderer("video", "--calidad", "previa", "--hilos", "1", "--mb", "1", timeout=720)
    _, width, height = inspect_video(source)
    if (width, height) != (540, 960):
        raise WorkflowError("El video salió con un tamaño inesperado. Vuelve a producirlo.")
    outputs = folder / "videos"
    outputs.mkdir(exist_ok=True)
    key = uuid4().hex
    target = outputs / f"{key}.mp4"
    if settings["format"] == "landscape":
        checked(
            ["ffmpeg", "-v", "error", "-y", "-i", str(source), "-vf",
             "scale=-2:720,pad=1280:720:(ow-iw)/2:0:color=0x172920,setsar=1",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", str(target)],
            log, timeout=120,
        )
    else:
        shutil.copyfile(source, target)
    seconds, width, height = inspect_video(target)
    if settings["format"] == "landscape" and (width, height) != (1280, 720):
        raise WorkflowError("El video salió con un tamaño inesperado. Vuelve a producirlo.")
    return key, seconds


def process(store, project_id, action):
    folder = store.folder(project_id)
    job = folder / "engine"
    row = store.get(project_id)
    try:
        if action == Action.PREPARE:
            prepare(store, project_id, row, job)
            return
        # Chrome and FFmpeg share local compute resources.
        with media_lock, (folder / f"{action}.log").open("wb") as log:
            if action == Action.VOICE:
                prepare_voice(job, log)
                store.narrated(project_id)
            else:
                key, seconds = produce_video(job, folder, json.loads(row["settings"]), log)
                store.completed(project_id, key, seconds)
    except WorkflowError as exc:
        store.failed(project_id, str(exc))
    except Exception:
        logger.exception("Falló la etapa %s del proyecto %s", action, project_id)
        messages = {
            Action.PREPARE: "Ocurrió un error al preparar la explicación. Inténtalo de nuevo.",
            Action.VOICE: "No se pudo generar el audio. Revisa que la voz Helena en español esté instalada en Windows.",
            Action.RENDER: "No se pudo terminar el video. Revisa la configuración local y vuelve a intentarlo.",
        }
        store.failed(project_id, messages[action])
