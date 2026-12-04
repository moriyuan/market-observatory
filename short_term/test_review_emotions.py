from .test_review import DAYS, client, view, write


API = "/api/short-term/review"


def submit(client, tags, **options):
    day = DAYS[5]
    current = client.get(API + "/data", params=dict(day=day, overview=True)).json()
    level = options.pop("level", 0)
    return client.post(API + "/daily", params=dict(day=day), json=dict(
        node=dict(confirmed=True, start=level == 1, tags=tags, links=options.pop("links", {})),
        boundary=dict(level=level, version=current["boundary_version"]),
        journal=dict(revision=current["note"].get("rev", 0)), **options))


def test_private_emotions_reuse_color_without_mixing_theme_choices(client):
    r = submit(client, ["主升", "主升试探", "弱分歧", "回流", "周期中回流修复"],
               emotion_additions={" 主升试探 ": "pink", "主升": "neutral", "弱分歧": "pink",
                                  "回流": "neutral", "周期中回流修复": "pink"})
    assert r.is_success, r.text
    data = view(client, DAYS[4])
    assert data["emotion_choices"] == {
        "拐点": "bright-red", "拐点确认": "bright-red", "主升": "red", "高潮": "deep-red",
        "主升中分化弱分歧": "light-green", "高位震荡": "light-pink", "分歧": "green",
        "周期中修复回流": "red", "退潮": "deep-green", "冰点": "deep-green",
        "连续冰点": "deep-green", "大盘放量节点": "deep-red",
        "主升试探": "pink", "弱分歧": "light-green", "回流": "pink", "周期中回流修复": "red",
    }
    assert data["emotion_aliases"]["周期中回流修复"] == data["emotion_choices"]["周期中修复回流"]
    assert "主升试探" not in data["judgment_choices"]["states"]
    assert not data["note"].get("rev")
    assert submit(client, ["主升试探"], emotion_additions={"主升试探": "green"}).is_success
    assert view(client, DAYS[5])["emotion_choices"]["主升试探"] == "pink"
    assert "emotion_choices" not in client.get(API + "/data?market_only=true").json()
    client.headers["X-Review-Key"] = "b" * 64
    assert "主升试探" not in view(client, DAYS[5])["emotion_choices"]


def test_emotions_validate_and_roll_back_with_daily_preview(client):
    for name, color in ((" ", "neutral"), ("字"*25, "pink"), ("两\n行", "red"), ("试探", "#fff")):
        assert submit(client, [name], emotion_additions={name: color}).status_code == 422
    r = submit(client, ["试探"], level=1, emotion_additions={"试探": "neutral"})
    assert r.is_success and r.json()["preview"]
    data = view(client, DAYS[5])
    assert "试探" not in data["emotion_choices"] and not data["note"].get("rev")


def test_legacy_edits_retain_hidden_emotions_and_links(client):
    assert submit(client, ["反抽", "冰点"], links={"反抽": "题材"},
                  emotion_additions={"反抽": "neutral"}).is_success
    old = submit(client, ["主升"], additions={"forms": [], "states": []}).json()["node"]
    assert set(old["tags"]) == {"主升", "反抽"} and old["links"]["反抽"] == "题材"
    assert submit(client, [], emotion_additions={}).json()["node"]["tags"] == []
    assert "反抽" in view(client, DAYS[5])["emotion_choices"]
    day = DAYS[4]
    assert write(client, day, {"node": {"tags": ["反抽", "主升"]}}).is_success
    assert write(client, day, {"node": {"tags": ["主升"]}}, 1, judgment_additions={}).is_success
    assert view(client, day)["note"]["node"]["tags"] == ["反抽", "主升"]
