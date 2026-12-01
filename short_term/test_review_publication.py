"""Review wake checks must detect changes from the separate collector without revealing notes."""

import re

from .review_store import ReviewStore
from .test_review import DAYS, client, write


def test_publication_persists_tracks_actual_commits_and_scopes_history(tmp_path):
    reader = ReviewStore(tmp_path)
    writer = ReviewStore(tmp_path)
    first, last = DAYS[:2]

    def publication(day=None):
        with reader.connect() as db:
            return reader.publication(db, day)

    assert publication()["day"] is None
    with writer.connect() as db:
        writer.put(db, "scores", first, {"ice": 1})
    first_version = publication(first)["version"]
    with writer.connect() as db:
        writer.put(db, "scores", first, {"ice": 1})
        writer.put(db, "scores", last, {"ice": 2})
    last_version = publication()["version"]
    assert publication(first) == dict(day=first, latest=last, version=first_version)
    assert last_version != first_version
    with writer.connect() as db:
        db.execute("UPDATE scores SET body='{}' WHERE day=?", (first,))
        db.rollback()
    assert publication()["version"] == last_version
    with writer.connect() as db:
        writer.put(db, "heights", first, {"boards": 3})
    assert publication(first)["version"] != first_version
    assert publication()["version"] != last_version
    with ReviewStore(tmp_path).connect() as db:
        assert reader.publication(db) == publication()
    with writer.connect() as db:
        db.execute("DELETE FROM scores WHERE day=?", (last,))
    assert publication()["day"] == first


def test_version_and_chart_fetch_are_public_and_only_change_for_public_facts(client):
    url = "/api/short-term/review"
    day = DAYS[3]
    headers = {"X-Review-Key": "", "X-Preview-Token": ""}

    def version():
        response = client.get(url + "/version", params={"day": day}, headers=headers)
        assert response.status_code == 200
        return response.json()

    original = version()
    assert write(client, day, {"node": {"assessment": "私人判断"}}).status_code == 200
    assert version() == original
    store = client.app.state.short_term.review
    with store.connect() as db:
        store.put(db, "scores", day, {"ice": 3, "climax": 4})
    current = version()
    assert current != original
    chart = client.get(url + "/chart-data", params={"day": day}, headers=headers).json()
    assert set(chart) == {"publication", "day", "series", "score"}
    assert chart["publication"] == current
    assert chart["score"]["ice"] == 3
    assert "私人判断" not in str(chart)
    html = client.get(url + "/chart", params={"day": day, "kind": "emotion"}, headers=headers).text
    assert re.search(r'name="review-public-version" content="([^"]+)"', html)[1] == current["version"]
    patch = client.get(url + "/data", params={"day": day, "market_only": True}).json()
    assert patch["publication"] == current and patch["series"] == chart["series"]
    assert not {"note", "calendar", "archives", "prevPlan"} & patch.keys()
    assert "私人判断" not in str(patch)
