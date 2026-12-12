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
from explicame.verification import VerificationError
from explicame.video_input import build_job, scene_plan

from backend.academy import coordinator
from backend.academy.concepts import build_concept
from backend.academy.contracts import Plan
from backend.academy.lessons import build_study
from backend.academy.studio import studio_report
from backend.schemas.projects import Action
from backend.services.education import build_package
from backend.services.openrouter import InterpretationError, media_environment

logger = logging.getLogger(__name__)
media_lock = Lock()


class WorkflowError(Exception):
    pass


def render_plan(settings):
    return {"format": settings["format"], "quality": "previa", "fps": 30, "threads": 1, "motion_blur": 1,
            "size": [1280, 720] if settings["format"] == "landscape" else [540, 960]}


def prepare(store, project_id, row, job):
    store.progress(project_id, 0)
    settings = json.loads(row["settings"])
    try:
        if row["interpretation"]:
            spec = coordinator.restore(row["interpretation"])
        else:
            spec = coordinator.plan(row["prompt"], settings)
            store.interpreted(project_id, spec)
    except InterpretationError as error:
        raise WorkflowError(str(error)) from None
    if coordinator.next_question(spec):
        store.wait_for_answer(project_id)
        return

    store.progress(project_id, 1)
    try:
        solution, report = coordinator.solve(spec)
    except InterpretationError as error:
        raise WorkflowError(str(error)) from None
    except VerificationError as error:
        logger.warning("Verificación fallida en %s: %s", project_id, error)
        raise WorkflowError("El cálculo no pasó la verificación física. Revisa el enunciado antes de continuar.") from None
    except (ValueError, ArithmeticError):
        raise WorkflowError("Revisa la operación, los datos y las unidades del problema.") from None
    store.progress(project_id, 2)
    try:
        if isinstance(spec, Plan) and spec.tool in coordinator.CONCEPTS:
            audience = coordinator.LEVELS[spec.level]
            package, script, visual, shots = build_concept(spec, row["prompt"], audience)
            topic = package.topic
            launch = "Explicación conceptual"
            results = {}
            solution = {"inputs": {}, "results": {}, "steps": []}
            template = TEMPLATE.with_name("escena-estudio.html")
        elif isinstance(spec, Plan):
            tool = coordinator.REGISTRY[spec.tool]
            package, script = build_study(spec, tool, solution, row["prompt"])
            topic = tool.title
            launch = " · ".join(str(item.value) + (" " + item.unit if item.unit else "")
                                for item in spec.inputs.values() if item.source != "supuesto")[:90]
            results = solution.answers
            visual, shots = study_visual(spec, solution, script)
            solution = {"inputs": visual["inputs"], "results": results,
                        "steps": [s.model_dump() for s in solution.steps]}
            template = TEMPLATE.with_name("escena-estudio.html")
            audience = coordinator.LEVELS[spec.level]
        else:
            level = settings.get("level", "auto")
            audience = {"primary": "general", "secondary": "students", "high": "students",
                        "university": "advanced"}.get(level, settings["audience"])
            package, script = build_package(spec, solution, report, audience, row["prompt"])
            topic = "Tiro parabólico"
            launch = f"{spec.speed.value:g} m/s a {spec.angle.value:g}°"
            results = {key: round(solution["results"][key], 2) or solution["results"][key]
                       for key in ("t_flight", "h_max", "range")}
            visual, shots, template = None, scene_plan(solution), TEMPLATE
            audience = coordinator.LEVELS.get(level) if level != "auto" else {
                "general": "público general", "students": "estudiantes", "advanced": "nivel avanzado"}[audience]
    except InterpretationError as error:
        raise WorkflowError(str(error)) from None
    except (ValueError, ArithmeticError):
        raise WorkflowError("No se pudieron validar los materiales de estudio. Revisa los datos e inténtalo de nuevo.") from None
    production = {
        "topic": topic,
        "studio": studio_report(script, shots, topic, audience),
        "problem_spec": spec.model_dump(),
        "verification": report,
        "scene_plan": shots,
        "narration": {"mode": "windows_sapi_rehearsal", "source": "voz.txt"},
        "render": render_plan(settings),
    }
    build_job(job, row["prompt"], solution, script, template, production=production, visual=visual)
    store.prepared(project_id, production | {
        "launch": launch,
        "script": script["text"],
        "results": results,
        "calculation": {"results": solution["results"], "steps": solution["steps"]},
        "scenes": [shot["description"] for shot in shots],
    }, package)


def study_visual(spec, solution, script):
    inputs = {k: d.value for k, d in spec.inputs.items()}
    frames = [{"title": s.title, "formula": s.formula, "operation": s.substitution, "answer": s.display}
              for s in solution.steps]
    motion = spec.tool.startswith("horizontal")
    visual = {"title": spec.topic, "motion": motion, "inputs": inputs, "frames": frames,
              "anchors": script["anchors"], "answers": [s.display for s in solution.final()]}
    if motion:
        visual["duration"] = inputs.get("time") or solution.answers["flight"]
    labels = (["Avance horizontal", "Distancia recorrida", "Caída vertical", "Efecto de la gravedad", "Desplazamientos"]
              if motion else ["Datos iniciales", "Operaciones paso a paso", "Detalle de la fórmula", "Comprobación", "Resultado"])
    shots = [{"anchor": anchor, "description": label, "variables": inputs if i == 0 else solution.answers}
             for i, (anchor, label) in enumerate(zip(script["anchors"], labels, strict=True))]
    return visual, shots


def checked(command, log, *, env=None, timeout=60):
    subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, env=media_environment() if env is None else env,
                   check=True, timeout=timeout)


def inspect_video(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration",
         "-of", "json", str(path)], capture_output=True, check=True, text=True, timeout=15, env=media_environment(),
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
    plan = render_plan(settings)
    env = media_environment()
    env["NODE_PATH"] = os.pathsep.join(filter(None, [str(ROOT / "jobs" / "node_modules"), env.get("NODE_PATH")]))
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    preload = ROOT / "backend" / "services" / "local-render.cjs"

    def run_renderer(*args, timeout):
        node, *command = render.engine_cmd(job, *args)
        checked([node, "--require", str(preload), *command], log, env=env, timeout=timeout)

    run_renderer("comprobar", timeout=90)
    source = job / "resultados" / "video-previa.mp4"
    source.unlink(missing_ok=True)
    run_renderer("video", "--calidad", plan["quality"], "--fps", str(plan["fps"]),
                 "--hilos", str(plan["threads"]), "--mb", str(plan["motion_blur"]), timeout=720)
    _, width, height = inspect_video(source)
    if (width, height) != (540, 960):
        raise WorkflowError("El video salió con un tamaño inesperado. Vuelve a producirlo.")
    outputs = folder / "videos"
    outputs.mkdir(exist_ok=True)
    key = uuid4().hex
    target = outputs / f"{key}.mp4"
    if plan["format"] == "landscape":
        checked(
            ["ffmpeg", "-v", "error", "-y", "-i", str(source), "-vf",
             "scale=-2:720,pad=1280:720:(ow-iw)/2:0:color=0x172920,setsar=1",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", str(target)],
            log, timeout=120,
        )
    else:
        shutil.copyfile(source, target)
    seconds, width, height = inspect_video(target)
    if [width, height] != plan["size"]:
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
