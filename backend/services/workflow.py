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

from backend.academy import coordinator, development, scenes, scientific
from backend.academy.concepts import build_concept
from backend.academy.contracts import Plan
from backend.academy.lessons import build_study
from backend.academy.studio import studio_report
from backend.schemas.projects import Action
from backend.services.education import build_package
from backend.services.narration_optimizer import optimize_narration
from backend.services.openrouter import InterpretationError, media_environment
from backend.services import voice
from backend.services.intake import problem_input
from backend.services.timeline import inline, recording, step

logger = logging.getLogger(__name__)
media_lock = Lock()


class WorkflowError(Exception):
    pass


def render_plan(settings):
    return {"format": settings["format"], "quality": "previa", "fps": 30, "threads": 1, "motion_blur": 1,
            "size": [1280, 720] if settings["format"] == "landscape" else [540, 960]}


GIVEN_LABELS = {"speed": "Rapidez inicial", "angle": "Ángulo de lanzamiento", "height": "Altura inicial",
                "gravity": "Gravedad"}


def interpretation_info(spec):
    """What the interpreter returned, in plain values the workflow panel can show."""
    data = spec.model_dump(mode="json")
    if isinstance(spec, Plan):
        given = [{"label": d["label"], "value": d["value"], "unit": d.get("unit"), "source": d.get("source")}
                 for key,d in data["inputs"].items() if key != "target"]
        tool = coordinator.REGISTRY.get(spec.tool)
        title = tool.title if tool else spec.topic
    else:
        given = [{"label": GIVEN_LABELS[name], "value": data[name]["value"], "unit": data[name]["unit"],
                  "source": data[name]["source"]} for name in GIVEN_LABELS if data.get(name)]
        title = "Tiro parabólico"
    return {"interpreter": data["interpreter"], "model": data.get("interpreter_model"), "tool": data["tool"],
            "tool_title": title, "inputs": given, "unknowns": data["unknowns"],
            **({"discipline": data["discipline"]} if data.get("discipline") else {}),
            **({"topic": data["topic"], "method": data["method"]} if data.get("method") else {})}


def prepare(store, project_id, row, job):
    store.progress(project_id, 0)
    settings = json.loads(row["settings"])
    cache = job / "source-problem.json"
    prompt, sources = row["prompt"], []
    try:
        if row["interpretation"]:
            spec = coordinator.restore(row["interpretation"])
            if cache.is_file():
                source = json.loads(cache.read_text("utf8"))
                prompt, sources = source["text"], source["sources"]
        else:
            with step("interpret") as info:
                prompt, images, sources = problem_input(prompt, json.loads(row["attachments"]), job.parent,
                    allow_vision=os.getenv("EXPLICAME_VISION") == "1" and os.getenv("EXPLICAME_INTERPRETER") == "openrouter")
                info.update(sources=sources)
                spec = coordinator.plan(prompt, settings, images=images, diagnostics=info)
                info.update(interpretation_info(spec))
                if sources:
                    job.mkdir(exist_ok=True)
                    cache.write_text(json.dumps({"text":prompt,"sources":sources},ensure_ascii=False),"utf8")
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
            with step("teach") as info:
                package, script, visual, shots = build_concept(spec, prompt, audience)
                info.update(provider="openrouter", model=getattr(package, "educator_model", None))
            inline("materials", within="teach")
            topic = package.topic
            launch = "Explicación conceptual"
            results = {}
            solution = {"inputs": {}, "results": {}, "steps": []}
            template = TEMPLATE.with_name("escena-estudio.html")
        elif isinstance(spec, Plan):
            tool = scientific.tool_for_plan(spec) if spec.tool == coordinator.GENERAL else coordinator.REGISTRY[spec.tool]
            package, script = build_study(spec, tool, solution, prompt, recovery_dir=job)
            topic = spec.topic or tool.title
            launch = (" · ".join(
                f"{item.value:g}°" if isinstance(item.value, (int, float)) and item.unit in ("°", "º", "deg", "grados", "grado")
                else str(item.value) + (" " + item.unit if item.unit else "")
                for item in spec.inputs.values() if item.source != "supuesto"
            )[:90] or topic[:90])
            results = solution.answers
            dev = development.build_math_development(spec, solution, prompt)
            visual, shots = study_visual(spec, solution, script, prompt=prompt, dev=dev)
            solution = {"inputs": visual["inputs"], "results": results,
                        "steps": [s.model_dump() for s in solution.steps],
                        "development": dev}
            template = TEMPLATE.with_name("escena-estudio.html")
            audience = coordinator.LEVELS[spec.level]
        else:
            level = settings.get("level", "auto")
            audience = {"primary": "general", "secondary": "students", "high": "students",
                        "university": "advanced"}.get(level, settings["audience"])
            package, script = build_package(spec, solution, report, audience, prompt, recovery_dir=job)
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
    with step("script") as info:
        production = {
            "topic": topic,
            "studio": studio_report(script, shots, topic, audience),
            "problem_spec": spec.model_dump(),
            "verification": report,
            "scene_plan": shots,
            "narration": {"mode": "elevenlabs" if voice.provider() == "elevenlabs" else "windows_sapi_rehearsal",
                          "source": "voz.txt"},
            "render": render_plan(settings),
            **({"input_sources": sources, "source_text": prompt} if sources else {}),
        }
        build_job(job, prompt, solution, script, template, production=production, visual=visual)
        info.update(scenes=len(shots), words=production["studio"].get("words"),
                    rhythm=production["studio"].get("rhythm_source"))
    with step("save_package"):
        store.prepared(project_id, production | {
            "launch": launch,
            "script": script["text"],
            "results": results,
            "calculation": {
                "results": solution["results"],
                "steps": solution["steps"],
                **({"development": solution["development"]} if "development" in solution else {}),
            },
            "scenes": [shot["description"] for shot in shots],
        }, package)


def study_visual(spec, solution, script, *, prompt="", dev=None):
    dev_payload = dev if dev is not None else development.build_math_development(spec, solution, prompt)
    return scenes.plan_visual_scene(spec, solution, script, prompt, dev_payload)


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


def _run_sapi_voice(job, log, *, fallback_from=None, fallback_reason=None):
    if sys.platform != "win32" or not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise WorkflowError("La narración local requiere la voz en español de Windows y las herramientas locales de video.")
    checked(
        [sys.executable, "-c", "from pathlib import Path; from explicame.voice_rehearsal import synthesize; "
         "import sys; synthesize(Path(sys.argv[1]))", str(job)],
        log, timeout=120,
    )
    if not (job / "voz" / "voz.wav").is_file():
        raise WorkflowError("No se pudo guardar la narración local.")
    dur = None
    words_count = None
    tl_path = job / "voz" / "timeline.json"
    if tl_path.is_file():
        try:
            tl = json.loads(tl_path.read_text("utf8"))
            dur = tl.get("dur")
            words_count = len(tl.get("palabras", []))
        except (OSError, ValueError):
            pass
    info = {
        "provider": "sapi",
        "model": "Helena",
        "voice_id": "Microsoft Helena Desktop",
        "sync": "syllable_estimated",
        **({"duration": dur} if dur is not None else {}),
        **({"words": words_count} if words_count is not None else {}),
        **({"fallback_from": fallback_from, "fallback_reason": fallback_reason} if fallback_from else {}),
    }
    return info


def _prepare_narration_versions(job):
    original = (job / "voz.txt").read_text("utf8").strip()
    anchors = []
    topic = ""
    results = {}
    if (job / "script.json").is_file():
        try:
            anchors = json.loads((job / "script.json").read_text("utf8")).get("anchors") or []
        except (OSError, ValueError):
            pass
    if (job / "intelligence.json").is_file():
        try:
            topic = json.loads((job / "intelligence.json").read_text("utf8")).get("topic") or ""
        except (OSError, ValueError):
            pass
    if (job / "solution.json").is_file():
        try:
            results = json.loads((job / "solution.json").read_text("utf8")).get("results") or {}
        except (OSError, ValueError):
            pass
    opt = optimize_narration(original, anchors, topic=topic, verified_results=results)
    (job / "voz-original.txt").write_text(opt["original_script"], "utf8")
    (job / "voz-narracion.txt").write_text(opt["optimized_script"], "utf8")
    return opt


def prepare_voice(job, log):
    try:
        active = voice.provider()
        fallback = voice.fallback_provider()
    except voice.VoiceError as error:
        raise WorkflowError(str(error)) from None

    opt = _prepare_narration_versions(job)
    narration_meta = {
        "optimizer": opt["optimizer"],
        "optimizer_model": opt.get("optimizer_model"),
        "original_script": opt["original_script"],
        "optimized_script": opt["optimized_script"],
    }

    if active == "elevenlabs":
        try:
            details = voice.synthesize(job, log, script_override=opt["optimized_script"])
            return details | narration_meta
        except voice.VoiceError as error:
            if fallback == "sapi":
                logger.warning("ElevenLabs falló (%s); usando respaldo Windows SAPI.", error)
                return _run_sapi_voice(job, log, fallback_from="elevenlabs", fallback_reason=str(error)) | narration_meta
            raise WorkflowError(str(error)) from None

    return _run_sapi_voice(job, log) | narration_meta


def produce_video(job, folder, settings, log):
    if not (ENGINE_DIR / "scripts" / "render.mjs").is_file() or not shutil.which("node"):
        raise WorkflowError("Falta configurar el motor local de video. Puedes volver a intentarlo después de configurarlo.")
    if not (job / "voz" / "voz.wav").is_file():
        raise WorkflowError("No se encontró la narración aprobada. Crea un proyecto para prepararla de nuevo.")
    try:
        scenes.validate_job_scene_before_render(job)
    except ValueError as exc:
        raise WorkflowError(str(exc)) from None
    plan = render_plan(settings)
    env = media_environment()
    env["NODE_PATH"] = os.pathsep.join(filter(None, [str(ROOT / "jobs" / "node_modules"), env.get("NODE_PATH")]))
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    env["PYTHON_BIN"] = sys.executable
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
    key = uuid4().hex + "-dual"
    primary, alternate = outputs / f"{key}.mp4", outputs / f"{key}-alt.mp4"
    landscape_first = plan["format"] == "landscape"
    landscape, vertical = (primary, alternate) if landscape_first else (alternate, primary)
    try:
        shutil.copyfile(source, vertical)
        checked(
            ["ffmpeg", "-v", "error", "-y", "-i", str(source), "-vf",
             "scale=-2:720,pad=1280:720:(ow-iw)/2:0:color=0x172920,setsar=1",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", str(landscape)],
            log, timeout=120,
        )
        seconds, w_v, h_v = inspect_video(vertical)
        landscape_seconds, w_h, h_h = inspect_video(landscape)
        if (w_v, h_v, w_h, h_h) != (540, 960, 1280, 720) or abs(seconds - landscape_seconds) > .1:
            raise WorkflowError("Los dos formatos no pasaron la validación. Puedes volver a producir el video.")
    except Exception:
        primary.unlink(missing_ok=True)
        alternate.unlink(missing_ok=True)
        raise
    return key, seconds


def process(store, project_id, action):
    folder = store.folder(project_id)
    job = folder / "engine"
    with recording(store, project_id):
        while True:
            row = store.get(project_id)
            run(store, project_id, action, row, folder, job)
            row = store.get(project_id)
            if not json.loads(row["settings"]).get("auto_produce") or row["status"] != "pending":
                return
            action = {"script": Action.VOICE, "narration": Action.RENDER}.get(row["phase"])
            if not action or not store.claim(project_id, action):
                return


def run(store, project_id, action, row, folder, job):
    try:
        if action == Action.PREPARE:
            prepare(store, project_id, row, job)
            return
        # Chrome and FFmpeg share local compute resources.
        with media_lock, (folder / f"{action}.log").open("wb") as log:
            if action == Action.VOICE:
                with step("voice") as info:
                    details = prepare_voice(job, log)
                    if details:
                        info.update(details)
                store.narrated(project_id)
            else:
                with step("render") as info:
                    key, seconds = produce_video(job, folder, json.loads(row["settings"]), log)
                    info.update(seconds=round(seconds, 2), size=render_plan(json.loads(row["settings"]))["size"],
                                formats=["vertical", "landscape"])
                with step("save_video"):
                    store.completed(project_id, key, seconds)
    except WorkflowError as exc:
        preserved = (" El paquete educativo y los cálculos siguen disponibles." if action != Action.PREPARE else "")
        store.failed(project_id, str(exc) + preserved)
    except Exception:
        logger.exception("Falló la etapa %s del proyecto %s", action, project_id)
        messages = {
            Action.PREPARE: "Ocurrió un error al preparar la explicación. Inténtalo de nuevo.",
            Action.VOICE: "No se pudo generar el audio. El paquete sigue disponible. Revisa la configuración de voz.",
            Action.RENDER: "No se pudo terminar el video. El paquete y la narración siguen disponibles.",
        }
        store.failed(project_id, messages[action])
