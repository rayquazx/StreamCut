"""Removing the banner: this clip / all clips, persistent (no re-injection from the batch or defaults),
undo/redo, banner library with reference counting, and the real export render without the banner."""

import subprocess
import threading
from pathlib import Path

import numpy as np

from streamcut_engine.composition.render import build_graph, render_clip
from streamcut_engine.media.tools import NO_WINDOW, find_tool
from streamcut_engine.projects import ProjectStore
from streamcut_engine.schemas import ClipCompositionView

from .test_analysis_pipeline import cfg_dir  # noqa: F401
from .test_composition_api import comp, ff  # noqa: F401


def banner(tmp: Path, name: str = "logo.png", color: str = "white@0.6") -> Path:
    png = tmp / name
    ff(["-f", "lavfi", "-i", f"color=c={color}:s=400x100,format=rgba", "-frames:v", "1", str(png)])
    return png


def files(projects_dir: Path, pid: str) -> set[str]:
    folder = Path(ProjectStore(projects_dir).load(pid).dir) / "assets"
    return {f.name for f in folder.glob("*.png")}


def view(c, pid, mid) -> dict:
    return c.get(f"/projects/{pid}/clips/{mid}/composition").json()


def export_spec(c, pid, mid):
    """The render spec the export uses (CompositionService.spec_for_render on the current clip data)."""
    v = ClipCompositionView.model_validate(view(c, pid, mid))
    return c.app.state.composition.spec_for_render(pid, v, threading.Event())


def export_frame(c, pid, mid, out: Path) -> np.ndarray:
    """Really render 1 s of the clip like the export and return the frame at 0.5 s (grey)."""
    clip = render_clip(export_spec(c, pid, mid), out, threading.Event(), max_seconds=1)
    raw = subprocess.run([find_tool("ffmpeg"), "-v", "error", "-ss", "0.5", "-i", str(clip), "-frames:v", "1",
                          "-vf", "scale=270:480", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True, check=True, creationflags=NO_WINDOW).stdout
    return np.frombuffer(raw, np.uint8).reshape(480, 270).astype(int)


# --- this clip / all clips, persistence --------------------------------------------------------


def test_remove_batch_banner_from_one_clip_only(comp, projects_dir):  # noqa: F811
    c, pid, mid, tmp = comp
    asset = c.post(f"/projects/{pid}/banner", json={"path": str(banner(tmp))}).json()["asset"]
    body = c.delete(f"/projects/{pid}/clips/{mid}/banner", params={"scope": "clip"}).json()
    assert body["view"]["clip"]["banner_off"] is True and body["view"]["clip"]["banner_asset"] is None
    assert body["unused_files"] == []  # the batch still uses it
    p = ProjectStore(projects_dir).load(pid)
    assert p.composition.banner_asset == asset  # other clips keep it
    assert p.clip_compositions[mid].banner_off is True


def test_removal_is_saved_and_never_comes_back_from_batch_or_defaults(comp, projects_dir):  # noqa: F811
    c, pid, mid, tmp = comp
    c.post(f"/projects/{pid}/banner", json={"path": str(banner(tmp))})
    c.delete(f"/projects/{pid}/clips/{mid}/banner", params={"scope": "clip"})
    # a new engine instance over the same folder = next launch; reading the view = switching steps
    from fastapi.testclient import TestClient

    from streamcut_engine.main import create_app

    from .conftest import TOKEN
    from .test_composition_api import FakeFaces
    app = create_app(token=TOKEN, projects_dir=projects_dir, face_detector=FakeFaces)
    with TestClient(app, headers={"X-Engine-Token": TOKEN}) as c2:
        for _ in range(2):
            v = view(c2, pid, mid)
            assert v["clip"]["banner_off"] is True and v["clip"]["banner"] is not None  # position default only, no file
            assert ClipCompositionView.model_validate(v).clip.banner_asset is None
        spec = c2.app.state.composition.spec_for_render(pid, ClipCompositionView.model_validate(v), threading.Event())
        assert spec.banner is None


def test_remove_from_all_clips_and_the_batch(comp, projects_dir):  # noqa: F811
    c, pid, mid, tmp = comp
    asset = c.post(f"/projects/{pid}/banner", json={"path": str(banner(tmp))}).json()["asset"]
    body = c.delete(f"/projects/{pid}/clips/{mid}/banner", params={"scope": "all"}).json()
    assert body["unused_files"] == [asset]
    p = ProjectStore(projects_dir).load(pid)
    assert p.composition.banner_asset is None
    assert all(not cc.banner_asset and not cc.banner_off for cc in p.clip_compositions.values())
    assert asset in files(projects_dir, pid)  # the file stays in the library


# --- undo / redo ------------------------------------------------------------------------------


def test_undo_restores_everything_and_redo_removes_again(comp, projects_dir):  # noqa: F811
    c, pid, mid, tmp = comp
    asset = c.post(f"/projects/{pid}/banner", json={"path": str(banner(tmp))}).json()["asset"]
    clip = view(c, pid, mid)["clip"]
    clip["banner"].update(x=12, y=60, w=55)  # custom position and size
    c.put(f"/projects/{pid}/clips/{mid}/composition", json=clip)
    body = c.delete(f"/projects/{pid}/clips/{mid}/banner", params={"scope": "all"}).json()
    v = c.post(f"/projects/{pid}/clips/{mid}/banner/restore", json=body["undo"]).json()  # Ctrl+Z
    assert v["batch"]["banner_asset"] == asset
    assert (v["clip"]["banner"]["x"], v["clip"]["banner"]["y"], v["clip"]["banner"]["w"]) == (12, 60, 55)
    assert export_spec(c, pid, mid).banner is not None
    again = c.delete(f"/projects/{pid}/clips/{mid}/banner", params={"scope": "all"}).json()  # Ctrl+Y
    assert again["view"]["batch"]["banner_asset"] is None and again["undo"]["batch_asset"] == asset


def test_undo_fails_clearly_if_the_file_was_deleted_from_the_library(comp):  # noqa: F811
    c, pid, mid, tmp = comp
    asset = c.post(f"/projects/{pid}/banner", json={"path": str(banner(tmp))}).json()["asset"]
    body = c.delete(f"/projects/{pid}/clips/{mid}/banner", params={"scope": "all"}).json()
    c.delete(f"/projects/{pid}/banners/{asset}")
    r = c.post(f"/projects/{pid}/clips/{mid}/banner/restore", json=body["undo"])
    assert r.status_code == 409 and r.json()["code"] == "banner_file_missing"


# --- banner library: reference counting ----------------------------------------------------------


def test_library_counts_references_and_deletes_only_unused_files(comp, projects_dir):  # noqa: F811
    c, pid, mid, tmp = comp
    shared = c.post(f"/projects/{pid}/banner", json={"path": str(banner(tmp))}).json()["asset"]
    own = c.post(f"/projects/{pid}/banner", params={"moment_id": mid}, json={"path": str(banner(tmp, "own.png"))}).json()["asset"]
    lib = {b["asset"]: b["uses"] for b in c.get(f"/projects/{pid}/banners").json()}
    assert lib == {shared: 1, own: 1}
    r = c.delete(f"/projects/{pid}/banners/{own}")
    assert r.status_code == 409 and r.json()["code"] == "banner_in_use"  # still referenced
    assert own in files(projects_dir, pid)
    c.delete(f"/projects/{pid}/clips/{mid}/banner")  # removes the clip's own banner
    lib = {b["asset"]: b["uses"] for b in c.get(f"/projects/{pid}/banners").json()}
    assert lib[own] == 0
    after = c.delete(f"/projects/{pid}/banners/{own}").json()
    assert [b["asset"] for b in after] == [shared] and own not in files(projects_dir, pid)
    # a library banner can be used again
    info = c.post(f"/projects/{pid}/banners/{shared}/use", params={"moment_id": mid}).json()
    assert info["asset"] == shared and view(c, pid, mid)["clip"]["banner_asset"] == shared


def test_new_batch_banner_shows_in_every_clip_again(comp):  # noqa: F811
    c, pid, mid, tmp = comp
    c.post(f"/projects/{pid}/banner", json={"path": str(banner(tmp))})
    c.delete(f"/projects/{pid}/clips/{mid}/banner", params={"scope": "clip"})
    c.post(f"/projects/{pid}/banner", json={"path": str(banner(tmp, "second.png"))})
    assert view(c, pid, mid)["clip"]["banner_off"] is False


# --- export reads the same clip data (no cache, no template) --------------------------------------


def test_export_render_has_no_banner_after_removal_and_has_it_after_undo(comp, tmp_path):  # noqa: F811
    c, pid, mid, tmp = comp
    before = export_frame(c, pid, mid, tmp_path / "before.mp4")  # never had a banner
    c.post(f"/projects/{pid}/banner", json={"path": str(banner(tmp, color="0xff00ff"))})
    clip = view(c, pid, mid)["clip"]
    clip["banner"].update(x=10, y=40, w=80)
    c.put(f"/projects/{pid}/clips/{mid}/composition", json=clip)
    with_banner = export_frame(c, pid, mid, tmp_path / "with.mp4")
    body = c.delete(f"/projects/{pid}/clips/{mid}/banner", params={"scope": "clip"}).json()
    removed = export_frame(c, pid, mid, tmp_path / "removed.mp4")
    c.post(f"/projects/{pid}/clips/{mid}/banner/restore", json=body["undo"])
    undone = export_frame(c, pid, mid, tmp_path / "undone.mp4")

    region = (slice(int(0.40 * 480), int(0.40 * 480 + 0.8 * 270 / 4)), slice(int(0.10 * 270), int(0.90 * 270)))
    diff = lambda a, b: float(np.abs(a[region] - b[region]).mean())  # noqa: E731
    assert diff(with_banner, before) > 20  # the banner is clearly visible in the export
    assert diff(removed, before) < 3  # after removal: identical to a clip that never had one
    assert diff(undone, with_banner) < 3  # Ctrl+Z: back in the export
    _, graph = build_graph(export_spec(c, pid, mid), stream=True)
    assert "[bn]" in graph
