"""Composition per project (batch) and per clip (moment): storage, auto-crop, preview, checks."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..analysis.cache import file_sig, fingerprint, write_json_atomic
from ..analysis.config import load_yaml
from ..analysis.moments import MomentService
from ..cache import project_cache
from ..errors import EngineError
from ..media import ffmpeg
from ..models import ensure_model, model_path
from ..projects import ProjectStore
from ..schemas import (
    PRESET_SIZES,
    BannerInfo,
    BatchComposition,
    ClipComposition,
    ClipCompositionView,
    CropTrack,
    FormatPreset,
    OverlayBox,
    Project,
)
from ..tasks import run_in_thread
from . import assets, safezones
from .faces import FaceDetector
from .render import GRAPH_VERSION, RenderSpec, render_preview
from .track import detect_track

log = logging.getLogger(__name__)

CROPS_DIR = "crops"
PREVIEWS_DIR = "previews"
MAX_PREVIEWS = 60


def default_detector() -> FaceDetector:
    from .faces import YuNet

    ensure_model("yunet", threading.Event())
    return YuNet(model_path("yunet") / "yunet.onnx")


def normalize_format(batch: BatchComposition) -> BatchComposition:
    """Presets always carry their canonical size; sizes are even."""
    if batch.format.preset != FormatPreset.custom:
        w, h = PRESET_SIZES[batch.format.preset.value]
        batch.format.width, batch.format.height = w, h
    batch.format.width -= batch.format.width % 2
    batch.format.height -= batch.format.height % 2
    return batch


class CompositionService:
    def __init__(
        self,
        store: ProjectStore,
        moments: MomentService,
        detector_factory: Callable[[], FaceDetector] = default_detector,
    ) -> None:
        self.store = store
        self.moments = moments
        self.detector_factory = detector_factory
        self._detector: FaceDetector | None = None
        self._lock = threading.Lock()
        self._crop_locks: dict[str, asyncio.Lock] = {}
        # set by the editor: adds subtitles, cuts and banner timing to a render spec
        self.decorate: Callable[[Project, ClipCompositionView, RenderSpec], RenderSpec] | None = None

    # --- helpers -----------------------------------------------------------------
    def _moment(self, project_id: str, moment_id: str) -> tuple[float, float]:
        m = next((x for x in self.moments.list(project_id).moments if x.id == moment_id), None)
        if m is None:
            raise EngineError("moment_not_found", f"Moment {moment_id} not found", 404)
        return m.start, m.end

    def _video(self, p: Project) -> Path:
        video = self.store.resolve(p, p.paths.video)
        if video is None or not video.is_file():
            raise EngineError("file_not_found", "Source video is missing", 404, params={"path": str(video)})
        return video

    @staticmethod
    def _source_size(p: Project, video: Path) -> tuple[int, int]:
        if p.metadata.width and p.metadata.height:
            return p.metadata.width, p.metadata.height
        info = ffmpeg.probe(video)
        return info.width or 1920, info.height or 1080

    @staticmethod
    def _defaults() -> dict[str, Any]:
        return load_yaml("composition.yaml")

    def effective_clip(self, clip: ClipComposition) -> ClipComposition:
        cfg = self._defaults()
        out = clip.model_copy(deep=True)
        if out.subtitles is None:
            out.subtitles = OverlayBox(**cfg["overlays"]["subtitles"])
        if out.banner is None:
            out.banner = OverlayBox(**cfg["overlays"]["banner"])
        return out

    def _banner_path(self, p: Project, clip: ClipComposition) -> Path | None:
        name = clip.banner_asset or p.composition.banner_asset
        if not name:
            return None
        path = Path(p.dir) / "assets" / Path(name).name
        return path if path.is_file() else None

    # --- batch -------------------------------------------------------------------
    def get_batch(self, project_id: str) -> BatchComposition:
        return normalize_format(self.store.load(project_id).composition)

    def put_batch(self, project_id: str, batch: BatchComposition) -> BatchComposition:
        if batch.banner_asset:
            batch.banner_asset = Path(batch.banner_asset).name
        with self._lock:
            p = self.store.load(project_id)
            p.composition = normalize_format(batch)
            self.store.save(p)
        return p.composition

    # --- clip --------------------------------------------------------------------
    def put_clip(self, project_id: str, moment_id: str, clip: ClipComposition) -> None:
        self._moment(project_id, moment_id)
        if clip.banner_asset:
            clip.banner_asset = Path(clip.banner_asset).name
        with self._lock:
            p = self.store.load(project_id)
            p.clip_compositions[moment_id] = clip
            self.store.save(p)

    def _crop_cache(self, p: Project, moment_id: str) -> Path:
        return project_cache(p, CROPS_DIR) / f"{moment_id}.json"

    async def crop_track(self, project_id: str, moment_id: str, force: bool = False) -> CropTrack:
        """Face track for the clip window, cached in analysis/crops/<mid>.json."""
        p = self.store.load(project_id)
        start, end = self._moment(project_id, moment_id)
        video = self._video(p)
        src_w, src_h = self._source_size(p, video)
        cfg = self._defaults()["autocrop"]
        fp = fingerprint(v=1, start=start, end=end, video=file_sig(video), cfg=cfg)
        cache = self._crop_cache(p, moment_id)
        lock = self._crop_locks.setdefault(f"{project_id}/{moment_id}", asyncio.Lock())
        async with lock:
            if not force and cache.is_file():
                data = json.loads(cache.read_text(encoding="utf-8"))
                if data.get("fingerprint") == fp:
                    return CropTrack.model_validate(data["track"])

            def run(cancel: threading.Event) -> CropTrack:
                if self._detector is None:
                    self._detector = self.detector_factory()
                return detect_track(video, start, end, src_w, src_h, self._detector, cfg, cancel)

            track = await run_in_thread(run)
            write_json_atomic(cache, {"fingerprint": fp, "track": track.model_dump(mode="json")})
            log.info("crop track %s/%s: %s conf=%s", project_id, moment_id, track.source, track.confidence)
            return track

    async def view(self, project_id: str, moment_id: str, force_crop: bool = False) -> ClipCompositionView:
        p = self.store.load(project_id)
        start, end = self._moment(project_id, moment_id)
        video = self._video(p)
        src_w, src_h = self._source_size(p, video)
        batch = normalize_format(p.composition)
        clip = self.effective_clip(p.clip_compositions.get(moment_id, ClipComposition()))
        track = await self.crop_track(project_id, moment_id, force=force_crop)
        w, h = batch.format.width, batch.format.height
        banner = self._banner_path(p, clip)
        banner_aspect = None
        if banner is not None:
            info = assets.banner_info(banner)
            banner_aspect = info.width / info.height if info.height else None
        overlays = {
            "subtitles": (clip.subtitles if batch.subtitles_enabled else None, None),
            "banner": (clip.banner if batch.banner_enabled and banner is not None else None, banner_aspect),
        }
        zones, approximate = safezones.zones_px(batch.safe_platform, w, h)
        return ClipCompositionView(
            moment_id=moment_id, start=start, end=end, batch=batch, clip=clip,
            layout=clip.layout or batch.layout, frame=batch.format, crop=track,
            source_width=src_w, source_height=src_h,
            warnings=safezones.check(overlays, batch.safe_platform, w, h),
            zones=zones, zones_approximate=approximate,
        )

    # --- rendering ---------------------------------------------------------------
    def _spec(self, p: Project, view: ClipCompositionView, cancel: threading.Event, width: int | None) -> RenderSpec:
        video = self._video(p)
        out_w, out_h = view.frame.width, view.frame.height
        if width:  # previews at reduced size
            out_h = int(round(out_h * width / out_w))
            out_w = width
        second = Path(view.clip.second.file_path) if view.clip.second.kind == "file" and view.clip.second.file_path else None
        return RenderSpec(
            video=video, start=view.start, end=view.end, src_w=view.source_width, src_h=view.source_height,
            out_w=out_w, out_h=out_h, layout=view.layout, clip=view.clip, track=view.crop,
            background=assets.resolve(view.batch.background_id, cancel),
            banner=self._banner_path(p, view.clip) if view.batch.banner_enabled else None,
            banner_box=view.clip.banner, second_video=second,
        )

    def spec(self, project_id: str, view: ClipCompositionView, cancel: threading.Event, width: int | None = None) -> RenderSpec:
        """Full render spec: composition + (via the editor hook) subtitles, cuts, banner timing."""
        p = self.store.load(project_id)
        spec = self._spec(p, view, cancel, width)
        return self.decorate(p, view, spec) if self.decorate is not None else spec

    async def preview(self, project_id: str, moment_id: str, at: float, with_banner: bool = False,
                      with_subtitles: bool = False) -> Path:
        p = self.store.load(project_id)
        view = await self.view(project_id, moment_id)
        width = int(self._defaults()["preview"]["width"])
        spec = await run_in_thread(lambda c: self.spec(project_id, view, c, width))
        extras = [spec.subtitles.name if spec.subtitles and with_subtitles else None, spec.segments, spec.banner_range]
        key = hashlib.sha1(
            json.dumps([GRAPH_VERSION, view.model_dump(mode="json", exclude={"warnings", "zones"}), round(at, 1),
                        with_banner, width, extras], sort_keys=True, default=str).encode()
        ).hexdigest()[:16]
        folder = project_cache(p, PREVIEWS_DIR)
        dst = folder / f"{moment_id}-{key}.jpg"
        if dst.is_file():
            return dst
        await run_in_thread(lambda c: render_preview(spec, at, dst, c, with_banner, with_subtitles))
        previews = sorted(folder.glob("*.jpg"), key=lambda f: f.stat().st_mtime)
        for old in previews[:-MAX_PREVIEWS]:
            old.unlink(missing_ok=True)
        return dst

    def spec_for_render(self, project_id: str, view: ClipCompositionView, cancel: threading.Event) -> RenderSpec:
        return self.spec(project_id, view, cancel, None)

    # --- banner ------------------------------------------------------------------
    def upload_banner(self, project_id: str, path: Path, moment_id: str | None) -> BannerInfo:
        p = self.store.load(project_id)
        info = assets.import_banner(Path(p.dir), path)
        with self._lock:
            p = self.store.load(project_id)
            if moment_id:
                clip = p.clip_compositions.get(moment_id, ClipComposition())
                clip.banner_asset = info.asset
                p.clip_compositions[moment_id] = clip
            else:
                p.composition.banner_asset = info.asset
            self.store.save(p)
        return info

    def asset_path(self, project_id: str, name: str) -> Path:
        p = self.store.load(project_id)
        path = Path(p.dir) / "assets" / Path(name).name
        if not path.is_file():
            raise EngineError("asset_not_found", f"Asset {name} not found", 404)
        return path

