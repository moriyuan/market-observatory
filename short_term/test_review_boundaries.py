from .review_archives import phase_nodes
from .test_review import DAYS, client, write  # noqa: F401

ROOT = "/api/short-term/review"


def overview(client, day):
    return client.get(ROOT+"/data", params=dict(day=day, overview=True)).json()


def submit(client, day, level, *, name=None, apply=True, snapshot=None):
    snapshot = snapshot or overview(client, day)
    return write(client, day, {"node": {"confirmed": True, "start": level == 1, "tags": ["分歧"]}},
                 revision=snapshot["note"].get("rev", 0), confirm_boundary=apply,
                 boundary=dict(level=level, name=name, version=snapshot["boundary_version"]))


def test_phase_insertion_preview_and_concurrent_edits(client):
    a, b, c = DAYS[:3]
    assert submit(client, a, 2).status_code == 422
    assert not overview(client, a)["archives"]
    submit(client, a, 1).raise_for_status()
    snap = overview(client, b)
    assert not snap["archives"][0]["phase_nodes"]
    dry = submit(client, b, 2, name="分歧", apply=False).json()["preview"]
    assert "第 1 阶段" in dry[1] and "仍为 " + a in dry[-1]
    assert overview(client, b)["boundary_version"] == snap["boundary_version"]
    assert not overview(client, b)["note"].get("rev")
    submit(client, c, 2, name="回流").raise_for_status()
    assert submit(client, b, 2, snapshot=snap).status_code == 409
    assert not overview(client, b)["note"].get("rev")
    submit(client, b, 2, name="分歧").raise_for_status()
    saved = overview(client, c)
    assert [p["day"] for p in saved["archives"][0]["phase_nodes"]] == [a, b, c]
    assert saved["nodeDays"] == [a]
    assert submit(client, b, 2, name="分歧", apply=False).json()["revision"] == 1
    assert overview(client, c)["boundary_version"] == saved["boundary_version"]
    assert not client.get(ROOT+"/data?overview=true", headers={"X-Review-Key": "b"*64}).json()["archives"]


def test_promote_restore_and_merge(client):
    a,b,c = DAYS[:3]
    for d, level in [(a,1),(b,2),(c,2),(b,1)]:
        submit(client,d,level).raise_for_status()
    rows = overview(client,c)["archives"]
    assert rows[0]["start"] == b and len(rows[1]["phase_nodes"]) == 1
    assert len(client.get(ROOT+"/archive?start="+a).json()["phases"]) == 3
    submit(client,b,2,name="修复").raise_for_status()
    rows = overview(client,c)["archives"]
    assert rows[0]["status"] == "起点已撤销"
    assert [p["day"] for p in rows[1]["phase_nodes"]] == [a,b,c]
    submit(client,b,0).raise_for_status()
    assert [p["day"] for p in overview(client,c)["archives"][1]["phase_nodes"]] == [a,c]
    assert submit(client,a,2).status_code == 422
    assert overview(client,c)["nodeDays"] == [a]


def test_non_session_stage_dual_editor_and_legacy_save(client):
    a,b = DAYS[4:6]
    submit(client,a,1).raise_for_status()
    snap = overview(client,b)
    url = ROOT+"/archive?start="+a
    phases = [dict(start=a),dict(start="2026-11-28",name="回流")]
    body = dict(revision=0, description="保留原文", phases=phases, boundary_version=snap["boundary_version"])
    assert "preview" in client.post(url,json=body).json()
    assert client.get(url).json()["revision"] == 0
    client.post(url,json=dict(body,confirm_boundary=True)).raise_for_status()
    assert overview(client,b)["archives"][0]["phase_nodes"][1]["day"] == b
    assert submit(client,b,0,snapshot=snap).status_code == 409
    write(client,b,{"node":{"confirmed":True,"tags":["主升"]}}).raise_for_status()
    submit(client,b,2,name="加速").raise_for_status()
    detail = client.get(url).json()
    assert detail["phases"][1] == dict(start="2026-11-28",name="加速")
    assert detail["description"] == "保留原文"
    assert client.post(url,json=dict(body,confirm_boundary=True)).status_code == 409


def test_unknown_session_does_not_spill_into_next_stage():
    nodes = phase_nodes([dict(start=d) for d in DAYS[:3]], DAYS[2], [DAYS[0], DAYS[2]])
    assert [p["day"] for p in nodes] == [DAYS[0], None, DAYS[2]]
