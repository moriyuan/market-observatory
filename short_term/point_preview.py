"""Historical comparison of official scores and preserved legacy records."""
from contextlib import closing
import json
import sqlite3

from .review_points import RULES, points, VERSION


def preview(root, snapshot=None):
    with closing(sqlite3.connect((root/"review.sqlite3").resolve().as_uri()+"?mode=ro",uri=True)) as db:
        rows = []
        for day, body, old in db.execute("""SELECT s.day,s.body,l.body FROM scores s
                LEFT JOIN legacy_scores l ON l.day=s.day
                WHERE json_extract(s.body,'$.version')=? ORDER BY s.day""",(VERSION,)):
            new, legacy = json.loads(body), json.loads(old or "{}")
            rows.append(dict(day=day,items=new["items"],old=[legacy.get("ice"),legacy.get("climax")]))
    return dict(rules=RULES,rows=rows)
