"""Phase 5: look templates — save a clip's look (with its files), apply to another project, undo."""

from pathlib import Path

from streamcut_engine.projects import ProjectStore

from .test_analysis_pipeline import cfg_dir  # noqa: F401
from .test_composition_api import comp, ff  # noqa: F401
from .test_library import make, moment
from .test_music import _tone


def _styled(c, pid, mid, tmp):
    """Banner + watermark + music + a subtitle style + overlays on the composition project's clip."""
    png = tmp / "logo.png"
    ff(["-f", "lavfi", "-i", "color=c=white@0.6:s=400x100,format=rgba", "-frames:v", "1", str(png)])
    assert c.post(f"/projects/{pid}/banner", json={"path": str(png)}).status_code == 200
    assert c.post(f"/projects/{pid}/watermark", json={"path": str(png)}).status_code == 200
    batch = c.get(f"/projects/{pid}/composition").json()
    batch |= {"layout": "split", "hook_enabled": True, "progress": batch["progress"] | {"enabled": True, "color": "#22CC88"}}
    c.put(f"/projects/{pid}/composition", json=batch)
    clip = c.get(f"/projects/{pid}/clips/{mid}/composition").json()["clip"]
    clip["subtitles"] |= {"y": 61.0}
    clip["zoom"] = 1.4
    c.put(f"/projects/{pid}/clips/{mid}/composition", json=clip)
    music = c.post(f"/projects/{pid}/music", json={"path": str(_tone(tmp / "song.mp3"))}).json()
    edit = {"style_id": "karaoke", "style": {"size": 9.0}, "emoji_auto": True,
            "music": {"asset": music["asset"], "volume": 0.4, "duck_db": -15}}
    assert c.put(f"/projects/{pid}/clips/{mid}/edit", json={"edit": edit}).status_code == 200


def _other_project(projects_dir):
    store = ProjectStore(projects_dir)
    p = make(store, "other", "Streamer", 1_800_000_000, [moment("funny-1", 10, 30, "Другой клип", "funny", 80)], [])
    return store, p.id


def test_save_and_apply_a_look_to_another_project(comp, projects_dir):
    c, pid, mid, tmp = comp
    _styled(c, pid, mid, tmp)
    t = c.post("/templates", json={"name": "Мой стиль", "project_id": pid, "moment_id": mid}).json()
    assert t["parts"] == ["layout", "subtitles", "overlays", "music"], t
    assert set(t["assets"]) == {"banner", "watermark", "music"}
    folder = tmp / "user" / "templates" / t["id"]
    assert all((folder / name).is_file() for name in t["assets"].values())  # the look owns its files
    assert t["batch"]["layout"] == "split" and t["batch"]["progress"]["color"] == "#22CC88"
    assert t["clip"]["subtitles"]["y"] == 61.0 and t["clip"]["zoom"] == 1.4
    assert t["edit"]["style_id"] == "karaoke" and t["edit"]["music"] == {"volume": 0.4, "duck_db": -15.0, "offset": 0.0}
    assert t["has_thumb"] and c.get(f"/templates/{t['id']}/thumb").status_code == 200
    assert [x["id"] for x in c.get("/templates").json()] == [t["id"]]

    store, other = _other_project(projects_dir)
    before = store.load(other).composition
    r = c.post(f"/projects/{other}/templates/{t['id']}/apply", json={"scope": "clip", "moment_id": "funny-1"}).json()
    assert r["clips"] == 1 and {"format", "progress", "hook_enabled", "watermark"} <= set(r["skipped"])
    p = store.load(other)
    assert p.composition == before  # one clip: batch-wide settings untouched
    clip, edit = p.clip_compositions["funny-1"], p.clip_edits["funny-1"]
    assert clip.layout.value == "split" and clip.subtitles.y == 61.0 and clip.zoom == 1.4
    assert clip.banner_asset and (Path(p.dir) / "assets" / clip.banner_asset).is_file()  # imported into the project
    assert edit.style_id == "karaoke" and edit.style.size == 9.0 and edit.emoji_auto
    assert edit.music and edit.music.volume == 0.4 and (Path(p.dir) / "assets" / edit.music.asset).is_file()

    # undo puts the old look back
    assert c.post(f"/projects/{other}/templates/restore", json=r["undo"]).status_code == 204
    p = store.load(other)
    assert "funny-1" not in p.clip_compositions and "funny-1" not in p.clip_edits

    # the whole batch: selected clips + batch-wide settings
    c.patch(f"/projects/{other}/moments/funny-1", json={"selected": True})
    r = c.post(f"/projects/{other}/templates/{t['id']}/apply", json={"scope": "selected"}).json()
    assert r["clips"] == 1 and r["skipped"] == []
    p = store.load(other)
    assert p.composition.layout.value == "split" and p.composition.progress.enabled and p.composition.hook_enabled
    assert p.composition.banner_asset and p.composition.watermark_asset.startswith("watermark-")
    assert p.clip_compositions["funny-1"].banner_asset is None  # the batch banner is used
    assert p.clip_compositions["funny-1"].layout is None


def test_partial_template_and_delete(comp, projects_dir):
    c, pid, mid, tmp = comp
    _styled(c, pid, mid, tmp)
    t = c.post("/templates", json={"name": "Только субтитры", "project_id": pid, "moment_id": mid,
                                   "parts": ["subtitles"]}).json()
    assert t["assets"] == {} and set(t["batch"]) == {"subtitles_enabled", "subtitle_style"}
    assert set(t["clip"]) == {"subtitles"} and "music" not in t["edit"]
    store, other = _other_project(projects_dir)
    c.post(f"/projects/{other}/templates/{t['id']}/apply", json={"scope": "clip", "moment_id": "funny-1"})
    p = store.load(other)
    assert p.clip_edits["funny-1"].style_id == "karaoke" and p.clip_edits["funny-1"].music is None
    assert p.clip_compositions["funny-1"].layout is None and p.clip_compositions["funny-1"].banner_asset is None

    assert c.post(f"/projects/{other}/templates/{t['id']}/apply", json={"scope": "clip"}).json()["code"] == "invalid_request"
    assert c.delete(f"/templates/{t['id']}").json() == []
    assert not (tmp / "user" / "templates" / t["id"]).exists()
    assert c.post(f"/projects/{other}/templates/{t['id']}/apply", json={"scope": "selected"}).json()["code"] == "template_not_found"


def test_channel_template_is_applied_after_analysis(comp, projects_dir):
    from streamcut_engine.main import _channel_template
    from streamcut_engine.schemas import TaskInfo, TaskStatus

    c, pid, mid, tmp = comp
    _styled(c, pid, mid, tmp)
    t = c.post("/templates", json={"name": "Канал", "project_id": pid, "moment_id": mid}).json()
    store, other = _other_project(projects_dir)
    asked = []
    c.app.state.watcher.template_for = lambda platform, channel: asked.append((platform, channel)) or t["id"]
    info = TaskInfo(id="a1", kind="analysis", status=TaskStatus.done, progress=1.0, created_at=0.0, ref=other)
    _channel_template(c.app, info)
    assert asked == [("twitch", "Streamer")]
    p = store.load(other)
    assert p.composition.layout.value == "split" and p.composition.progress.enabled
    # other tasks / failures change nothing
    _channel_template(c.app, info.model_copy(update={"kind": "export"}))
    _channel_template(c.app, info.model_copy(update={"ref": "missing"}))  # logged, not raised
