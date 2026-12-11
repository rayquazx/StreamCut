"""Composition per project (batch) and per clip (moment): storage, auto-crop, preview, checks."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..analysis.cache import file_sig, fingerprint, write_json_atomic
from ..analysis.config import load_yaml
from ..detect.moments import MomentService
from ..cache import project_cache
from ..errors import EngineError
from ..media import ffmpeg
from ..models import ensure_model, model_path
from ..projects import ProjectStore
from ..schemas import (
    PRESET_SIZES,
    BannerInfo,
    BannerSnapshot,
    BatchComposition,
    ClipBannerState,
    ClipComposition,
    ClipCompositionView,
    CompositionNotice,
    CropTrack,
    FillMode,
    FormatPreset,
    LayoutKind,
    LibraryBanner,
    OverlayBox,
    Project,
    PxRect,
    ViewGeometry,
    ViewGeometryPart,
    WindowPoint,
)
from ..tasks import run_in_thread
from . import assets, safezones
from .faces import FaceDetector
from . import geometry as geo
from .render import GRAPH_VERSION, BackgroundInput, RenderSpec, render_preview
from .track import detect_track

if TYPE_CHECKING:
    from ..source.sections import SectionService

log = logging.getLogger(__name__)

CROPS_DIR = "crops"
PREVIEWS_DIR = "previews"
MAX_PREVIEWS = 60


def default_detector() -> FaceDetector:
    from .faces import YuNet

    ensure_model("yunet", threading.Event())
    return YuNet(model_path("yunet") / "yunet.onnx")


def _part(source: geo.SourceGeom, view: geo.View) -> ViewGeometryPart:
    """A geometry view for the UI (relative source coords, output px)."""
    win = view.window
    ts = sorted({t for t, _ in win.xs} | {t for t, _ in win.ys})
    return ViewGeometryPart(
        kind=view.kind,  # type: ignore[arg-type]
        box=PxRect(x=view.box.x, y=view.box.y, w=view.box.w, h=view.box.h),
        fg=PxRect(x=view.fg.x, y=view.fg.y, w=view.fg.w, h=view.fg.h),
        window_w=win.w / source.width, window_h=win.h / source.height,
        points=[WindowPoint(t=t, x=win.at(t)[0] / source.width, y=win.at(t)[1] / source.height) for t in ts],
        upscale=view.upscale,
    )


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
        # set by the app: fast-mode projects have the video only in pieces around the clips
        self.sections: SectionService | None = None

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

    def _locate(self, p: Project, start: float, end: float) -> tuple[Path, float]:
        """(file, base) showing source seconds [start, end]: file time = source time - base. In fast mode a
        missing piece is queued for download and the caller gets `section_pending` (the UI waits for it)."""
        if self.sections is not None and self.sections.is_partial(p):
            found = self.sections.locate(p, start, end)
            if found is None:
                task = self.sections.request(p.id, [(start, end)])
                raise EngineError("section_pending", "The clip's piece of video is being downloaded", 409,
                                  params={"task_id": task.id if task else ""})
            return found
        return self._video(p), 0.0

    async def ensure_video(self, project_id: str, moment_id: str) -> None:
        """Export: wait until the clip's piece is downloaded (nothing to do with the full video)."""
        if self.sections is None:
            return
        start, end = self._moment(project_id, moment_id)
        await self.sections.fetch(project_id, [(start, end)])

    @staticmethod
    def _source(video: Path) -> geo.SourceGeom:
        """Decoded size, SAR and rotation of the source (ffprobe, cached by file signature)."""
        return geo.probe_source(video)

    @staticmethod
    def _defaults() -> dict[str, Any]:
        return load_yaml("composition.yaml")

    def effective_clip(self, clip: ClipComposition, batch: BatchComposition | None = None) -> ClipComposition:
        cfg = self._defaults()
        out = clip.model_copy(deep=True)
        if out.fill is None:
            out.fill = batch.fill if batch is not None else FillMode.crop
        if out.subtitles is None:
            out.subtitles = OverlayBox(**cfg["overlays"]["subtitles"])
        if out.banner is None:
            out.banner = OverlayBox(**cfg["overlays"]["banner"])
        if out.hook is None:
            out.hook = OverlayBox(**cfg["overlays"]["hook"])
        if out.watermark is None:
            out.watermark = OverlayBox(**cfg["overlays"]["watermark"])
        return out

    @staticmethod
    def banner_name(p: Project, clip: ClipComposition) -> str | None:
        """The banner a clip really shows: none when removed for it, else its own, else the batch one."""
        if clip.banner_off:
            return None
        return clip.banner_asset or p.composition.banner_asset

    def _banner_path(self, p: Project, clip: ClipComposition) -> Path | None:
        name = self.banner_name(p, clip)
        if not name:
            return None
        path = Path(p.dir) / "assets" / Path(name).name
        return path if path.is_file() else None

    @staticmethod
    def _watermark_path(p: Project) -> Path | None:
        name = p.composition.watermark_asset
        if not name:
            return None
        path = Path(p.dir) / "assets" / Path(name).name
        return path if path.is_file() else None

    def upload_watermark(self, project_id: str, path: Path) -> BannerInfo:
        """PNG logo for every clip of the batch (kept in <project>/assets/, not in the banner library)."""
        p = self.store.load(project_id)
        info = assets.import_banner(Path(p.dir), path, assets.WATERMARK_PREFIX)
        with self._lock:
            p = self.store.load(project_id)
            p.composition.watermark_asset = info.asset
            self.store.save(p)
        return info

    def remove_watermark(self, project_id: str) -> BatchComposition:
        """Drop the reference; the file stays, so re-adding the same logo is one click away in the OS dialog."""
        with self._lock:
            p = self.store.load(project_id)
            p.composition.watermark_asset = None
            self.store.save(p)
        return p.composition

    # --- batch -------------------------------------------------------------------
    def get_batch(self, project_id: str) -> BatchComposition:
        return normalize_format(self.store.load(project_id).composition)

    def put_batch(self, project_id: str, batch: BatchComposition) -> BatchComposition:
        if batch.banner_asset:
            batch.banner_asset = Path(batch.banner_asset).name
        if batch.watermark_asset:
            batch.watermark_asset = Path(batch.watermark_asset).name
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
        video, base = self._locate(p, start, end)
        src_w, src_h = self._source(video).display_size  # the detector sees undistorted faces
        cfg = self._defaults()["autocrop"]
        fp = fingerprint(v=1, start=start, end=end, video=file_sig(video), base=base, cfg=cfg)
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
                # the track's times are seconds from the clip start, so a piece only shifts where to read
                return detect_track(video, start - base, end - base, src_w, src_h, self._detector, cfg, cancel)

            track = await run_in_thread(run)
            write_json_atomic(cache, {"fingerprint": fp, "track": track.model_dump(mode="json")})
            log.info("crop track %s/%s: %s conf=%s", project_id, moment_id, track.source, track.confidence)
            return track

    async def view(self, project_id: str, moment_id: str, force_crop: bool = False) -> ClipCompositionView:
        p = self.store.load(project_id)
        start, end = self._moment(project_id, moment_id)
        video, _base = self._locate(p, start, end)
        source = self._source(video)
        batch = normalize_format(p.composition)
        raw = p.clip_compositions.get(moment_id, ClipComposition())
        clip = self.effective_clip(raw, batch)
        track = await self.crop_track(project_id, moment_id, force=force_crop)
        w, h = batch.format.width, batch.format.height
        layout = clip.layout or batch.layout
        plan = geo.plan(source, w, h, layout, clip, track)
        zones, approximate = safezones.zones_px(batch.safe_platform, w, h)
        auto = self._auto_overlays(raw, clip, plan, layout, zones, h)
        dw, dh = source.display_size
        banner = self._banner_path(p, clip)
        banner_aspect = None
        if banner is not None:
            info = assets.banner_info(banner)
            banner_aspect = info.width / info.height if info.height else None
        overlays = {
            "subtitles": (clip.subtitles if batch.subtitles_enabled else None, None),
            "banner": (clip.banner if batch.banner_enabled and banner is not None else None, banner_aspect),
        }
        return ClipCompositionView(
            moment_id=moment_id, start=start, end=end, batch=batch, clip=clip,
            layout=layout, frame=batch.format, crop=track,
            source_width=dw, source_height=dh,
            geometry=ViewGeometry(source_width=dw, source_height=dh, main=_part(source, plan.main),
                                  face=_part(source, plan.face) if plan.face else None),
            notices=[CompositionNotice(code=code, params=params) for code, params in plan.notices],
            warnings=safezones.check(overlays, batch.safe_platform, w, h),
            zones=zones, zones_approximate=approximate, auto_overlays=auto, fill_from_batch=raw.fill is None,
        )

    def _auto_overlays(self, raw: ClipComposition, clip: ClipComposition, plan: geo.Plan, layout: LayoutKind,
                       zones: list, out_h: int) -> list[str]:
        """Fit: the subtitles and the hook the user has not moved go into the blurred bands (in place in `clip`)."""
        if layout != LayoutKind.clean:
            return []
        side = {z.side: z.px for z in zones}
        hook_h = float(self._defaults()["layouts"].get("fit_hook_height", 8))
        assert clip.subtitles is not None and clip.hook is not None
        placed = geo.fit_overlays(plan.main, out_h, side.get("top", 0), side.get("bottom", 0),
                                  (clip.subtitles.h or 9) / 100 * out_h, hook_h / 100 * out_h)
        if placed is None:
            return []
        sub_y, hook_y, hook_band = placed
        auto = []
        if raw.subtitles is None:
            clip.subtitles = clip.subtitles.model_copy(update={"y": round(sub_y / out_h * 100, 2)})
            auto.append("subtitles")
        if raw.hook is None:
            clip.hook = clip.hook.model_copy(update={"y": round(hook_y / out_h * 100, 2),
                                                     "h": round(hook_band / out_h * 100, 2)})
            auto.append("hook")
        return auto

    # --- rendering ---------------------------------------------------------------
    def _spec(self, p: Project, view: ClipCompositionView, cancel: threading.Event, width: int | None,
              video: Path) -> RenderSpec:
        source = self._source(video)
        out_w, out_h = view.frame.width, view.frame.height
        # previews / proxy: the export frame computed at full size, scaled down only at the end
        scale_to = (width, int(round(out_h * width / out_w))) if width else None
        second = Path(view.clip.second.file_path) if view.clip.second.kind == "file" and view.clip.second.file_path else None
        return RenderSpec(
            video=video, start=view.start, end=view.end, src_w=source.width, src_h=source.height, sar=source.sar,
            out_w=out_w, out_h=out_h, layout=view.layout, clip=view.clip, track=view.crop,
            background=self._background(view.batch, cancel),
            banner=self._banner_path(p, view.clip) if view.batch.banner_enabled else None,
            banner_box=view.clip.banner, second_video=second, scale_to=scale_to, source_fps=p.metadata.fps,
            watermark=self._watermark_path(p), watermark_box=view.clip.watermark,
            watermark_opacity=view.batch.watermark_opacity,
        )

    @staticmethod
    def _background(batch: BatchComposition, cancel: threading.Event) -> BackgroundInput:
        bg = BackgroundInput("color", color="0x" + batch.background_color[1:]) if batch.background_id == "color" \
            else assets.resolve(batch.background_id, cancel)
        return replace(bg, blur=batch.bg_blur, dim=batch.bg_dim)

    def spec(self, project_id: str, view: ClipCompositionView, cancel: threading.Event, width: int | None = None) -> RenderSpec:
        """Full render spec: composition + (via the editor hook) subtitles, cuts, banner timing."""
        p = self.store.load(project_id)
        video, base = self._locate(p, view.start, view.end)
        spec = self._spec(p, view, cancel, width, video)
        spec = self.decorate(p, view, spec) if self.decorate is not None else spec
        # everything in the graph is relative to `start` (cuts, crop points, subtitles); a piece of the video
        # only moves where ffmpeg seeks, so shifting start/end is the whole difference
        return replace(spec, start=spec.start - base, end=spec.end - base) if base else spec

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

    async def source_frame(self, project_id: str, moment_id: str, at: float, width: int = 960) -> Path:
        """Original frame at clip time `at`, display proportions (the UI draws the crop window on it)."""
        p = self.store.load(project_id)
        start, end = self._moment(project_id, moment_id)
        video, base = self._locate(p, start, end)
        source = self._source(video)
        dw, dh = source.display_w, source.display_h
        w, h = geo.even(width), geo.even(width * dh / dw)
        at = min(max(at, 0.0), max(end - start - 0.05, 0.0))
        key = hashlib.sha1(json.dumps([str(video), file_sig(video), round(start + at, 1), w]).encode()).hexdigest()[:16]
        folder = project_cache(p, PREVIEWS_DIR)
        folder.mkdir(parents=True, exist_ok=True)  # may be the first file there (before any preview)
        dst = folder / f"src-{moment_id}-{key}.jpg"
        if not dst.is_file():
            await run_in_thread(lambda c: ffmpeg._run_ffmpeg(
                ["-ss", f"{start + at - base:.3f}", "-i", str(video), "-frames:v", "1",
                 "-vf", f"scale={w}:{h}:flags={geo.SCALE_FLAGS},setsar=1", "-q:v", "4", str(dst)], None, c))
        if not dst.is_file():
            raise EngineError("ffmpeg_failed", "Source frame was not created", 500)
        return dst

    # layout / crop / fit / PiP / webcam: shared by «Применить ко всем клипам»; overlays and banner stay per clip
    _SHARED_FIELDS = ("layout", "fill", "crop_mode", "manual_x", "manual_y", "zoom", "fit_y", "fit_zoom", "sharpen",
                      "split", "pip", "second")

    def apply_to_all(self, project_id: str, moment_id: str) -> int:
        """Copy the clip's geometry settings to every selected clip; returns how many clips changed."""
        self._moment(project_id, moment_id)
        selected = [m.id for m in self.moments.list(project_id).moments if m.selected and m.id != moment_id]
        with self._lock:
            p = self.store.load(project_id)
            source = p.clip_compositions.get(moment_id, ClipComposition())
            shared = source.model_dump(include=set(self._SHARED_FIELDS))
            for mid in selected:
                target = p.clip_compositions.get(mid, ClipComposition())
                p.clip_compositions[mid] = target.model_copy(update={k: getattr(source, k) for k in shared}, deep=True)
            self.store.save(p)
        return len(selected)

    def spec_for_render(self, project_id: str, view: ClipCompositionView, cancel: threading.Event) -> RenderSpec:
        return self.spec(project_id, view, cancel, None)

    # --- banner ------------------------------------------------------------------
    def upload_banner(self, project_id: str, path: Path, moment_id: str | None) -> BannerInfo:
        p = self.store.load(project_id)
        info = assets.import_banner(Path(p.dir), path)
        self._assign_banner(project_id, info.asset, moment_id)
        return info

    def _assign_banner(self, project_id: str, asset: str, moment_id: str | None) -> None:
        with self._lock:
            p = self.store.load(project_id)
            if moment_id:
                clip = p.clip_compositions.get(moment_id, ClipComposition())
                clip.banner_asset = asset
                clip.banner_off = False
                p.clip_compositions[moment_id] = clip
            else:  # a new banner for the whole batch shows in every clip again
                p.composition.banner_asset = asset
                for clip in p.clip_compositions.values():
                    clip.banner_off = False
            self.store.save(p)

    # --- banner removal and the banner library --------------------------------------------
    # Removing a banner only drops references (undo: restore_banner with the returned snapshot); the
    # file stays in the project's banner library (<project>/assets/) until "delete from library",
    # which is refused while anything still uses it. So Ctrl+Z always finds the file.

    @staticmethod
    def _banner_refs(p: Project) -> dict[str, int]:
        """asset -> number of references (the batch + every clip with its own banner)."""
        refs: dict[str, int] = {}
        names = [c.banner_asset for c in p.clip_compositions.values()] + [p.composition.banner_asset]
        for name in names:
            if name:
                refs[name] = refs.get(name, 0) + 1
        return refs

    def remove_banner(self, project_id: str, moment_id: str, scope: str) -> tuple[BannerSnapshot, list[str]]:
        """Remove the banner from this clip (scope=clip) or from every clip and the batch (scope=all).
        Returns the snapshot that undoes it and the files no longer used (kept in the library)."""
        self._moment(project_id, moment_id)
        with self._lock:
            p = self.store.load(project_id)
            snap = BannerSnapshot(
                batch_asset=p.composition.banner_asset,
                clips={mid: ClipBannerState(banner_asset=c.banner_asset, banner_off=c.banner_off)
                       for mid, c in p.clip_compositions.items()},
            )
            before = set(self._banner_refs(p))
            if scope == "all":
                p.composition.banner_asset = None
                for c in p.clip_compositions.values():
                    c.banner_asset, c.banner_off = None, False
            else:
                clip = p.clip_compositions.get(moment_id, ClipComposition())
                clip.banner_asset = None
                clip.banner_off = bool(p.composition.banner_asset)  # the batch banner must not come back here
                p.clip_compositions[moment_id] = clip
            unused = sorted(before - set(self._banner_refs(p)))
            self.store.save(p)
        log.info("banner removed from %s/%s (scope=%s), now unused (kept in library): %s", project_id, moment_id, scope, unused)
        return snap, unused

    def restore_banner(self, project_id: str, snap: BannerSnapshot) -> None:
        """Undo remove_banner(): batch and clip banner fields exactly as they were."""
        with self._lock:
            p = self.store.load(project_id)
            folder = Path(p.dir) / "assets"
            wanted = {snap.batch_asset} | {c.banner_asset for c in snap.clips.values()}
            missing = sorted(n for n in wanted if n and not (folder / Path(n).name).is_file())
            if missing:
                raise EngineError("banner_file_missing", f"Banner files are gone: {missing}", 409, params={"file": missing[0]})
            p.composition.banner_asset = snap.batch_asset
            for mid, c in p.clip_compositions.items():
                state = snap.clips.get(mid, ClipBannerState())
                c.banner_asset, c.banner_off = state.banner_asset, state.banner_off
            self.store.save(p)

    def banner_library(self, project_id: str) -> list[LibraryBanner]:
        p = self.store.load(project_id)
        refs = self._banner_refs(p)
        out = []
        for f in sorted((Path(p.dir) / "assets").glob("*.png"), key=lambda x: x.stat().st_mtime):
            if f.name.startswith(assets.WATERMARK_PREFIX):  # the watermark is not a banner
                continue
            try:
                info = assets.banner_info(f)
            except EngineError:
                continue
            out.append(LibraryBanner(asset=f.name, width=info.width, height=info.height, has_alpha=info.has_alpha,
                                     uses=refs.get(f.name, 0)))
        return out

    def delete_library_banner(self, project_id: str, name: str) -> list[LibraryBanner]:
        """Delete a banner file from disk, only when nothing references it."""
        with self._lock:
            p = self.store.load(project_id)
            name = Path(name).name
            uses = self._banner_refs(p).get(name, 0)
            if uses:
                raise EngineError("banner_in_use", f"Banner {name} is used {uses} time(s)", 409, params={"uses": uses})
            path = Path(p.dir) / "assets" / name
            if not path.is_file():
                raise EngineError("asset_not_found", f"Asset {name} not found", 404)
            path.unlink()
        log.info("banner %s deleted from the library of %s", name, project_id)
        return self.banner_library(project_id)

    def use_library_banner(self, project_id: str, name: str, moment_id: str | None) -> BannerInfo:
        """Put a library banner back: on one clip (moment_id) or on the whole batch."""
        p = self.store.load(project_id)
        path = Path(p.dir) / "assets" / Path(name).name
        if not path.is_file():
            raise EngineError("asset_not_found", f"Asset {name} not found", 404)
        info = assets.banner_info(path)
        self._assign_banner(project_id, info.asset, moment_id)
        return info

    def asset_path(self, project_id: str, name: str) -> Path:
        p = self.store.load(project_id)
        path = Path(p.dir) / "assets" / Path(name).name
        if not path.is_file():
            raise EngineError("asset_not_found", f"Asset {name} not found", 404)
        return path

