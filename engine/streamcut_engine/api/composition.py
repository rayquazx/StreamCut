import shutil
from pathlib import Path
from uuid import uuid4, UUID

import av
from fastapi import APIRouter, Request
from fastapi.responses import FileResponse

from ..composition import render_preview
from ..errors import EngineError
from ..schemas.composition import (
    AssetImport, Composition, CompositionAsset, CompositionPatch,
    CompositionPreview, PreviewRequest,
)

router = APIRouter(prefix="/projects/{project_id}/composition")


def assets_dir(project):
    return Path(project.dir) / "composition-assets"


def asset_file(folder: Path, asset_id: str) -> Path:
    try:
        key = UUID(asset_id).hex
        return next(p for p in folder.glob(key + ".*") if p.suffix != ".json")
    except (ValueError, StopIteration):
        raise EngineError("file_not_found", "Composition asset missing", 404)


@router.get("")
async def get_composition(project_id: str, request: Request) -> Composition:
    project = request.app.state.projects.load(project_id)
    return project.composition or Composition()


@router.patch("")
async def patch_composition(project_id: str, body: CompositionPatch, request: Request) -> Composition:
    return request.app.state.projects.update_composition(project_id, body)


@router.get("/assets")
def list_assets(project_id: str, request: Request) -> list[CompositionAsset]:
    folder = assets_dir(request.app.state.projects.load(project_id))
    return [CompositionAsset.model_validate_json(p.read_bytes()) for p in sorted(folder.glob("*.json"))]


@router.post("/assets")
def import_asset(project_id: str, body: AssetImport, request: Request) -> CompositionAsset:
    folder = assets_dir(request.app.state.projects.load(project_id))
    source = Path(body.path)
    formats = {".png": "png_pipe", ".jpg": "jpeg_pipe", ".jpeg": "jpeg_pipe", ".webp": "webp_pipe",
               ".mp4": "mov", ".mov": "mov", ".mkv": "matroska", ".webm": "matroska", ".avi": "avi"}
    allowed = {"banner": {".png"}, "background": {".jpg", ".jpeg", ".png", ".webp"},
               "video": {".mp4", ".mkv", ".webm", ".mov", ".avi"}}
    suffix = source.suffix.lower()
    if not source.is_absolute() or not source.is_file() or suffix not in allowed[body.kind]:
        raise EngineError("file_unreadable", "Unsupported composition asset", 422)
    try:
        with av.open(str(source), format=formats[suffix], options={"protocol_whitelist": "file"}) as container:
            stream = container.streams.video[0]
            frame = next(container.decode(stream))
    except (av.FFmpegError, IndexError, StopIteration, ValueError) as exc:
        raise EngineError("file_unreadable", "Invalid composition media", 422) from exc
    asset = CompositionAsset(id=uuid4().hex, name=source.name, kind=body.kind,
                             width=frame.width, height=frame.height)
    folder.mkdir(exist_ok=True)
    shutil.copyfile(source, folder / (asset.id + suffix))
    tmp = folder / (asset.id + ".tmp")
    tmp.write_text(asset.model_dump_json(), encoding="utf-8")
    tmp.replace(folder / (asset.id + ".json"))
    return asset


@router.get("/assets/{asset_id}")
def read_asset(project_id: str, asset_id: str, request: Request):
    return FileResponse(asset_file(assets_dir(request.app.state.projects.load(project_id)), asset_id))


@router.post("/preview")
def preview(project_id: str, body: PreviewRequest, request: Request) -> CompositionPreview:
    store = request.app.state.projects
    project = store.load(project_id)
    moment = next((m for m in request.app.state.moments.list(project_id).moments if m.id == body.moment_id), None)
    if moment is None:
        raise EngineError("moment_not_found", "Unknown moment", 404)
    path = store.resolve(project, project.paths.video)
    if not path or not path.is_file():
        raise EngineError("file_not_found", "Video missing", 404)
    return render_preview(project, path, moment, body, lambda key: asset_file(assets_dir(project), key))
