import shutil
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException
from pydantic import ValidationError

from backend.schemas.intelligence import ClarificationReply
from backend.schemas.projects import Action, GenerateRequest, Project, ProjectInput, ProjectStatus, ProjectSummary
from backend.academy.coordinator import apply_reply, catalog, concepts_enabled, restore, LEVELS
from backend.academy.studio import skill_status
from backend.services.openrouter import InterpretationError
from backend.services.store import present
from backend.services.uploads import save_attachments
from backend.services.workflow import process

router = APIRouter(prefix="/api/projects")
MAX_FILES = 4  # un video y tres imágenes o documentos


class FormError(HTTPException):
    """A multipart limit was exceeded; the message says which one."""


FILE_INPUTS = ("video", "materials")


def empty_upload(item):
    # An empty file input arrives as an empty text part (no filename) or a nameless empty file.
    return item == "" or isinstance(item, UploadFile) and not item.filename and not item.size


def form_error(detail):
    # Starlette reports multipart limits in English; say exactly what to fix.
    detail = str(detail)
    if detail.startswith("Too many files"):
        return FormError(400, "Puedes adjuntar hasta cuatro archivos: un video y tres imágenes o documentos. "
                              "Quita alguno e inténtalo de nuevo.")
    if detail.startswith("Too many fields"):
        return FormError(400, "El formulario envió más datos de los que este servidor acepta. Suele pasar cuando "
                              "la página y el servidor son de versiones distintas: reinicia ExplicaMe y recarga "
                              "la página con Ctrl+F5.")
    if "exceeded maximum size" in detail:
        return FormError(400, "El enunciado es demasiado largo. Escribe hasta 4,000 caracteres.")
    return FormError(400, "No se pudo leer el formulario. Recarga la página e inténtalo de nuevo.")


@router.get("/capabilities")
def capabilities():
    return {"tools": catalog(), "levels": LEVELS, "skills": skill_status(), "concepts": concepts_enabled()}


def create(store, data, videos, materials):
    if len(data.prompt) < 3 and (data.prompt or not materials):
        raise HTTPException(422, "Escribe un enunciado de entre 3 y 4,000 caracteres o adjunta el ejercicio.")
    project_id = str(uuid4())
    folder = store.folder(project_id)
    folder.mkdir()
    try:
        attachments = save_attachments(folder, videos, materials)
        prompt = " ".join(data.prompt.split())
        title = prompt[:72].rstrip() + ("…" if len(prompt) > 72 else "") if prompt else "Ejercicio adjunto"
        store.insert(project_id, title, data.prompt, data.model_dump(exclude={"prompt"}), attachments)
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return present(store.get(project_id), detail=True)


@router.post("", status_code=201, response_model=Project)
async def create_project(request: Request):
    store = request.app.state.store
    try:
        if request.headers.get("content-type", "").startswith("application/json"):
            data = ProjectInput.model_validate_json(await request.body())
            return await run_in_threadpool(create, store, data, [], [])
        try:
            form = await request.form(max_files=MAX_FILES, max_fields=len(ProjectInput.model_fields) + len(FILE_INPUTS),
                                      max_part_size=32 * 1024)
        except StarletteHTTPException as exc:
            if exc.status_code == 400:
                raise form_error(exc.detail) from None
            raise
        try:
            data = ProjectInput.model_validate(dict(form))
            # Optional file inputs left empty mean nothing was attached.
            videos, materials = ([item for item in form.getlist(key) if not empty_upload(item)]
                                 for key in FILE_INPUTS)
            return await run_in_threadpool(create, store, data, videos, materials)
        finally:
            await form.close()
    except ValidationError as exc:
        field = exc.errors()[0].get("loc")
        message = ("Escribe un tema de entre 3 y 4,000 caracteres." if field == ("prompt",)
                   else "Revisa las opciones del proyecto e inténtalo de nuevo.")
        raise HTTPException(422, message) from None


@router.get("", response_model=list[ProjectSummary])
def list_projects(request: Request):
    return [present(row) for row in request.app.state.store.list()]


def lookup(request, project_id):
    store = request.app.state.store
    row = store.get(str(project_id))
    if row is None:
        raise HTTPException(404, "No encontramos este proyecto.")
    return store, row


@router.get("/{project_id}", response_model=Project)
def get_project(project_id: UUID, request: Request):
    return present(lookup(request, project_id)[1], detail=True)


@router.get("/{project_id}/status", response_model=ProjectStatus)
def get_status(project_id: UUID, request: Request):
    return present(lookup(request, project_id)[1])


@router.post("/{project_id}/generate", status_code=202, response_model=ProjectStatus)
def generate(project_id: UUID, request: Request, tasks: BackgroundTasks, options: GenerateRequest = GenerateRequest()):
    store, _ = lookup(request, project_id)
    key = str(project_id)
    if not store.claim(key, options.action):
        raise HTTPException(409, "Esta etapa no está lista o ya se está procesando.")
    state = present(store.get(key))
    tasks.add_task(process, store, key, options.action)
    return state


@router.post("/{project_id}/clarification", status_code=202, response_model=ProjectStatus)
def clarify(project_id: UUID, request: Request, tasks: BackgroundTasks, reply: ClarificationReply):
    store, row = lookup(request, project_id)
    original = row["interpretation"]
    if row["phase"] != "clarification" or not original:
        raise HTTPException(409, "El proyecto ya no está esperando esta respuesta.")
    try:
        updated = apply_reply(restore(original), reply.field, reply.answer)
    except InterpretationError as error:
        raise HTTPException(422, str(error)) from None
    key = str(project_id)
    if updated is None or not store.resume(key, original, updated):
        raise HTTPException(409, "El proyecto ya no está esperando esta respuesta.")
    state = present(store.get(key))
    tasks.add_task(process, store, key, Action.PREPARE)
    return state


def media(request, project_id, *, download=False, narration=False, format=None):
    store, row = lookup(request, project_id)
    folder = store.folder(str(project_id))
    if narration and present(row)["narration_url"]:
        target = folder / "engine" / "voz" / "voz.wav"
    elif not narration and row["video_key"]:
        state = present(row)
        selected = state["settings"].get("format", "vertical")
        if format is not None and format not in state["video_formats"]:
            raise HTTPException(404, "Este formato todavía no está disponible.")
        suffix = "-alt" if format and format != selected else ""
        target = folder / "videos" / f"{row['video_key']}{suffix}.mp4"
    else:
        raise HTTPException(404, "El archivo todavía no está disponible.")
    if not target.is_file() or not target.resolve().is_relative_to(folder.resolve()):
        raise HTTPException(404, "No encontramos el archivo de este proyecto.")
    return FileResponse(
        target, media_type="audio/wav" if narration else "video/mp4",
        filename=f"explicame-ensayo-{str(project_id)[:8]}-{format or selected}.mp4" if download else None,
        headers={"Cache-Control": "private, no-store"},
    )


@router.get("/{project_id}/video")
def video(project_id: UUID, request: Request, format: str | None = None):
    return media(request, project_id, format=format)


@router.get("/{project_id}/download")
def download(project_id: UUID, request: Request, format: str | None = None):
    return media(request, project_id, download=True, format=format)


@router.get("/{project_id}/narration")
def narration(project_id: UUID, request: Request):
    return media(request, project_id, narration=True)
