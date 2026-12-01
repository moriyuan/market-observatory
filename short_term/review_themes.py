"""Resolve the actual close-date memberships of the three review themes."""

from .review_cycle import ranked
from .sources.base import SourceError


def enrich_themes(store, source, day):
    with store.connect() as db:
        fact = store.get(db, "facts", day, {})
        universe = store.get(db, "universe", day, {})
    names = [r["name"] for r in ranked(fact)[:3]]
    pending = [name for name in names if name not in universe.get("theme_books", {})]
    if not pending:
        return
    packet = source.fetch_resumption(day, allow_partial=True)
    plates = {t["name"]: str(t["code"]) for t in packet["themes"]}
    for name in pending:
        plate = plates.get(name, "")
        if len(plate) != 6 or not plate.isdigit():
            continue
        try:
            book = source.review_members(day, plate)
        except SourceError:
            continue
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            universe = store.get(db, "universe", day, {})
            universe.setdefault("theme_books", {})[name] = book
            store.put(db, "universe", day, universe)
