"""Historical comparison of official scores and preserved legacy records."""
from contextlib import closing
import json
import sqlite3

from .review_points import RULES, VERSION, points


def preview(root, snapshot=None):
    with closing(sqlite3.connect((root/"review.sqlite3").resolve().as_uri()+"?mode=ro",uri=True)) as db:
        rows = []
        for day, body, old in db.execute("""SELECT s.day,s.body,l.body FROM scores_v1 s
                LEFT JOIN legacy_scores l ON l.day=s.day
                WHERE json_extract(s.body,'$.version')=? ORDER BY s.day""",(VERSION,)):
            new, legacy = json.loads(body), json.loads(old or "{}")
            rows.append(dict(day=day,items=new["items"],old=[legacy.get("ice"),legacy.get("climax")]))
    return dict(rules=RULES,rows=rows)


def preview_v2(root, *, asof=None, recent=None, include_day=None):
    from . import emotion_v2

    with closing(sqlite3.connect((root/'review.sqlite3').resolve().as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('BEGIN')
        end = db.execute('SELECT max(day) FROM facts WHERE day<=?',(asof or '9999-12-31',)).fetchone()[0]
        if not end:
            return dict(rows=[])
        start = "0001-01-01" if recent is None else db.execute(
            'SELECT min(day) FROM (SELECT day FROM sessions WHERE day<=? ORDER BY day DESC LIMIT ?)',
            (end,recent)).fetchone()[0] or end
        rows = []
        for day, body, old_body in db.execute("""SELECT s.day,s.body,v.body FROM scores s
                LEFT JOIN scores_v1 v USING(day) WHERE s.day BETWEEN ? AND ?
                AND json_extract(s.body,'$.version')=? ORDER BY s.day""",(start,end,emotion_v2.VERSION)):
            score,old = json.loads(body),json.loads(old_body or '{}')
            old_items = old.get('items',[])
            rows.append(dict(day=day, **{k:score[k] for k in ('items','totals','lamps','tags','streaks',
                             'streak_min','volume_ratio','capacity_ratio','micro','drain_pending','one_word')},
                             old=[old.get('ice'),old.get('climax')],
                             limit_gap=score.get("limit_gap"),old_theme=old_items[9][1:] if len(old_items)>9 else [None,None],
                             old_coverage=[len(old.get('subs',{}).get(k,[])) for k in ('ice','climax')]))
    return dict(version=emotion_v2.VERSION,rules=emotion_v2.RULES,styles=list(emotion_v2.STYLES),rows=rows)
