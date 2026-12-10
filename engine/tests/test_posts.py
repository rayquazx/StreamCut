"""Phase 5: titles, captions and hashtags per platform (templates and a fake local model)."""

from pathlib import Path

import pytest

from streamcut_engine.errors import EngineError
from streamcut_engine.posts import rules
from streamcut_engine.posts.service import clean_base
from streamcut_engine.projects import ProjectStore

from .test_library import make, moment, words


class FakeModel:
    name = "ollama"
    model = "fake:1b"

    def __init__(self, answer=None, fail: Exception | None = None):
        self.answer = answer or {"title": "Босс победил сам себя 😂😂 #fail", "caption": "Никто не ожидал. #lol",
                                 "hashtags": ["#EldenRing", "провал", "боссы", "смешное", "игры", "стрим"]}
        self.fail = fail
        self.calls = 0

    def complete_json(self, system, user, schema):
        self.calls += 1
        if self.fail:
            raise self.fail
        assert "ну это просто смешно" in user and "Elden Ring" in user and "по-русски" in system
        return self.answer


@pytest.fixture
def clip(client, projects_dir):
    store = ProjectStore(projects_dir)
    p = make(store, "a", "Streamer", 1_800_000_000, [moment("funny-1", 10, 30, "Смешной провал с боссом", "funny", 80)],
             [{"s": 10, "e": 30, "text": "", "words": words((11, "ну"), (12, "это"), (13, "просто"), (14, "смешно"))}])
    p.analysis = None
    store.save(p)
    return client, store, p.id


def ctx(**over) -> rules.PostContext:
    base = dict(moment_id="funny-1", title="Смешной провал с боссом", category="funny", language="ru",
                streamer="Streamer", game="Elden Ring", transcript="ну это просто смешно")
    return rules.PostContext(**(base | over))


def test_template_drafts_follow_each_platform():
    c = ctx()
    base = rules.base_from_rules(c)
    tiktok = rules.shape(base, c, "tiktok", "rules")
    shorts = rules.shape(base, c, "shorts", "rules")
    assert tiktok.title == "" and shorts.title == "Смешной провал с боссом"  # TikTok / Reels have no title field
    assert len(tiktok.hashtags) == 5 and tiktok.hashtags[-2:] == ["рекомендации", "стрим"]
    assert shorts.hashtags == ["смешное", "приколы", "shorts"]  # 3 at most, the platform's own tag kept
    assert "Elden Ring" in shorts.caption and "Elden Ring" not in tiktok.caption  # game line on YouTube only
    assert rules.base_from_rules(c).caption == base.caption  # the same clip always gets the same template
    # a template whose variable is empty is skipped; English templates for other languages
    no_streamer = rules.base_from_rules(ctx(streamer=None, language="de", moment_id="x"))
    assert "{" not in no_streamer.caption and no_streamer.tags == ["funny", "funnymoments", "lol"]
    assert rules.norm_tag("#Counter-Strike 2") == "CounterStrike2"
    text = rules.text_of(shorts)
    assert text.startswith("Смешной провал с боссом\n\n") and text.rstrip().endswith("#смешное #приколы #shorts")


def test_title_limit_cuts_on_a_word():
    long = rules.shape(rules.Base(title="слово " * 40, caption="x"), ctx(), "youtube", "rules")
    assert len(long.title) <= 100 and not long.title.endswith(" ")


def test_model_answer_is_cleaned():
    base = clean_base({"title": "Босс победил сам себя 😂😂 #fail", "caption": "Никто не ожидал. #lol",
                       "hashtags": "#EldenRing, провал"}, ctx())
    assert base.title == "Босс победил сам себя 😂" and base.caption == "Никто не ожидал." and base.tags == ["EldenRing", "провал"]
    with pytest.raises(ValueError):
        clean_base({"title": "  #только #теги ", "caption": "", "hashtags": []}, ctx())
    with pytest.raises(ValueError):  # small models drift into Chinese: such titles are dropped
        clean_base({"title": "标题标题", "caption": "x", "hashtags": []}, ctx(language="ru"))


def test_get_returns_templates_without_writing(clip):
    c, store, pid = clip
    r = c.get(f"/projects/{pid}/clips/funny-1/posts")
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body["posts"]) == {"tiktok", "shorts", "reels", "youtube"} and not body["saved"]
    assert body["limits"]["shorts"] == {"has_title": True, "title_max": 100, "caption_max": 5000, "hashtags_max": 3}
    assert body["texts"]["tiktok"].rstrip().endswith("#стрим")
    assert store.load(pid).clip_posts == {}
    assert c.get(f"/projects/{pid}/clips/nope/posts").json()["code"] == "moment_not_found"


def test_generate_with_the_model_keeps_user_edits_and_caches(clip):
    c, store, pid = clip
    fake = FakeModel()
    c.app.state.posts.client = lambda: fake
    body = c.post(f"/projects/{pid}/clips/funny-1/posts/generate", json={}).json()
    assert body["llm_used"] and body["saved"] and body["llm_error"] is None
    assert body["posts"]["shorts"]["title"] == "Босс победил сам себя 😂"
    assert body["posts"]["shorts"]["hashtags"] == ["EldenRing", "провал", "shorts"]
    assert body["posts"]["tiktok"]["caption"] == "Никто не ожидал."

    edited = c.put(f"/projects/{pid}/clips/funny-1/posts/tiktok",
                   json={"title": "", "caption": "Моя подпись", "hashtags": ["#мой тег", "мой_тег"]}).json()
    assert edited["posts"]["tiktok"] == {"title": "", "caption": "Моя подпись", "hashtags": ["мойтег", "мой_тег"],
                                         "edited": True, "source": "llm"}
    again = c.post(f"/projects/{pid}/clips/funny-1/posts/generate", json={}).json()
    assert again["posts"]["tiktok"]["caption"] == "Моя подпись"  # the user's text survives
    assert fake.calls == 1  # the same clip: the model's answer came from the cache
    forced = c.post(f"/projects/{pid}/clips/funny-1/posts/generate", json={"force": True, "platforms": ["tiktok"]}).json()
    assert forced["posts"]["tiktok"]["caption"] == "Никто не ожидал." and not forced["posts"]["tiktok"]["edited"]


def test_model_failure_falls_back_to_templates(clip):
    c, _, pid = clip
    c.app.state.posts.client = lambda: FakeModel(fail=EngineError("llm_failed", "timeout", 502))
    body = c.post(f"/projects/{pid}/clips/funny-1/posts/generate", json={}).json()
    assert body["llm_error"] == "llm_failed" and not body["llm_used"]
    assert all(p["source"] == "rules" for p in body["posts"].values())
    c.app.state.posts.client = lambda: None  # no Ollama
    assert c.post(f"/projects/{pid}/clips/funny-1/posts/generate", json={}).json()["llm_error"] == "llm_unavailable"
    assert c.put(f"/projects/{pid}/clips/funny-1/posts/vk", json={}).json()["code"] == "invalid_platform"


def test_caption_file_next_to_the_clip(clip, tmp_path):
    c, _, pid = clip
    out = c.app.state.posts.write_txt(pid, "funny-1", "shorts", tmp_path / "01_clip.mp4")
    assert Path(out) == tmp_path / "01_clip.txt"
    text = Path(out).read_text(encoding="utf-8")
    assert text.startswith("Смешной провал с боссом") and "#shorts" in text
    assert not list(tmp_path.glob("*.part.*"))
    # custom presets write the TikTok draft
    assert "#рекомендации" in Path(c.app.state.posts.write_txt(pid, "funny-1", "custom", tmp_path / "02.mp4")).read_text(encoding="utf-8")
