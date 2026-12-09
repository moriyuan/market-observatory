"""Read-only daily facts and isolated, versioned personal workspaces."""

import json
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Annotated, ClassVar, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .api import authenticated_write
from .navigation import with_appearance, with_navigation
from .review_data import chart_series, dashboard_data, detail, node_lookup, stock_identity
from .review_store import Conflict, load_note, owner_id, plan_publication, plan_snapshot, plan_versions, restore_plan_publication
from . import review_boundaries as boundaries
from . import limit_turnover
from . import review_focus
from .review_archives import (
    archive_detail,
    cycle_theme_ranking,
    strength_board,
    description_versions,
    directory,
    keep_formats,
    save_description,
    attach_stock_quotes,
    day_quotes,
)
from .terminal import now
from .sources.base import SourceError

ROOT = Path(__file__).parent


def latest_closed_date():
    clock = now()
    return clock.date() if clock.hour >= 15 else clock.date() - timedelta(days=1)


def private_response(response: Response):
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(
    prefix="/api/short-term/review", dependencies=[Depends(private_response)]
)
Text = Annotated[str, Field(max_length=6000)]
Short = Annotated[str, Field(max_length=150)]
Names = Annotated[list[Short], Field(max_length=100)]
Choice = Annotated[str, Field(min_length=1, max_length=24, pattern=r"^[^\x00-\x1f\x7f]+$")]
DEFAULT_CHOICES = {
    "states": ("启动", "延续", "主升", "分歧", "回流", "高潮", "退潮", "轮动"),
    "forms": ("连板接力", "高位抱团／绕异动", "300 弹性", "大容量趋势", "可转债"),
}
EmotionColor = Literal["neutral", "red", "deep-red", "bright-red", "light-green",
                       "green", "deep-green", "pink", "light-pink"]
DEFAULT_EMOTIONS = {
    "拐点": "bright-red", "拐点确认": "bright-red", "主升": "red", "高潮": "deep-red",
    "主升中分化弱分歧": "light-green", "高位震荡": "light-pink", "分歧": "green",
    "周期中修复回流": "red", "退潮": "deep-green", "冰点": "deep-green",
    "连续冰点": "deep-green", "大盘放量节点": "deep-red",
}
EMOTION_ALIASES = {
    "弱分歧": "light-green",
    "回流": "pink",
    "周期中回流修复": DEFAULT_EMOTIONS["周期中修复回流"],
}
Money = Annotated[float, Field(gt=0, lt=1e12, allow_inf_nan=False)]
Cost = Annotated[float, Field(ge=0, lt=1e12, allow_inf_nan=False)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Node(Model):
    start: bool = False
    confirmed: bool = False
    carriers_ready: bool = False
    tags: Names = []
    carriers: Names = []
    forms: Names = []
    leaders: Short = ""
    assessment: Text = ""
    links: dict[Short, Short] = {}
    theme_states: Annotated[dict[Short, Choice], Field(max_length=120)] = {}


class TradeIdea(Model):
    stock: Short = ""
    reason: Text = ""
    mode: Short = ""
    position: Short = ""
    condition: Text = ""


class HoldingPlan(Model):
    model_config = ConfigDict(str_strip_whitespace=False)

    stock: Short = ""
    position: Short = ""
    expectation: Text = ""
    response: Text = ""


class Mainline(Model):
    name: Short = ""
    outlook: Text = ""


class Plan(Model):
    model_config = ConfigDict(str_strip_whitespace=False)

    target: date | None = None
    confirmed: bool = False
    market: Text = ""
    themes: Text = ""
    modes: Text = ""
    node_expectation: Text = ""
    market_outlook: Text = ""
    mainlines: list[Mainline] = Field(default_factory=list, max_length=100)
    selected_modes: Names = []
    actions: Text = ""
    trade_ideas: list[TradeIdea] = Field(default_factory=list)
    holdings: list[HoldingPlan] = Field(default_factory=list)
    comparison: Text = ""


class Opportunity(Model):
    mode: Short
    version: Short
    code: Annotated[str, Field(pattern=r"^[0-9]{6}$")]
    theme: Short = ""
    carrier: Short = ""
    rule: Text = ""
    exit_rule: Text = ""
    state: Literal["候选", "未触发", "不可成交", "已触发可成交", "待核验"] = "候选"
    executed: bool = False
    source: Literal["事前计划", "盘中登记", "盘后补记"] = "事前计划"
    sim_in: Money | None = None
    sim_out: Money | None = None
    sim_cost: Cost | None = None
    real_in: Money | None = None
    real_out: Money | None = None
    real_cost: Cost | None = None
    memo: Text = ""

    @model_validator(mode="after")
    def valid_trade(self):
        if not self.mode or not self.version:
            raise ValueError("请输入模式名称和版本")
        if self.executed and self.state != "已触发可成交":
            raise ValueError("已执行样本须核对触发与可成交状态")
        if self.real_out is not None and not self.executed:
            raise ValueError("实际退出须有真实执行")
        return self


class Note(Model):
    node: Node = Node()
    plan: Plan = Plan()
    origins: dict[Short, date | None] = {}
    opportunities: Annotated[list[Opportunity], Field(max_length=200)] = []


class JudgmentAdditions(Model):
    states: Annotated[list[Choice], Field(max_length=120)] = []
    forms: Annotated[list[Choice], Field(max_length=100)] = []


class NodeBoundary(Model):
    level: Literal[0, 1, 2]
    name: Annotated[str, Field(max_length=40)] | None = None
    version: str = Field(max_length=64)


class Save(Model):
    boundary: NodeBoundary | None = None
    confirm_boundary: bool = False
    revision: int = Field(ge=0)
    trade_idea_fields_version: Literal[1, 2, 3] = 1
    plan_outlook_version: Literal[1, 2] = 1
    plan_mode_additions: Names = []
    judgment_additions: JudgmentAdditions | None = None
    plan_action: Literal["draft", "confirm"] | None = None
    note: Note


class TextMark(Model):
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    bold: bool = False
    color: Literal["", "red", "green", "blue", "orange", "purple"] = ""


class FormattedText(Model):
    text_fields: ClassVar[tuple[str, ...]]
    formats: dict[str, list[TextMark]] | None = None

    @model_validator(mode="after")
    def check_marks(self):
        # Offsets count Unicode code points in the stored (trimmed) plain text.
        for name, marks in (self.formats or {}).items():
            if name not in self.text_fields:
                raise ValueError("该字段不支持文字格式")
            merged = []
            for mark in marks:
                last = merged[-1] if merged else None
                if not (0 <= mark.start < mark.end <= len(getattr(self, name))) or (
                    last and last.end > mark.start
                ):
                    raise ValueError("文字格式的范围无效，请重新选择文字")
                if not (mark.bold or mark.color):
                    continue
                if last and last.end == mark.start and (last.bold, last.color) == (mark.bold, mark.color):
                    last.end = mark.end
                else:
                    merged.append(mark)
            self.formats[name] = merged
        if self.formats is not None:
            self.formats = {k: v for k, v in self.formats.items() if v}
        return self


class CyclePhase(Model):
    start: date
    name: Annotated[str, Field(max_length=40)] = ""


Identity = Annotated[str, Field(max_length=16, pattern=r"^[^\x00-\x1f\x7f]*$")]


class CycleCoreStock(Model):
    code: Annotated[str, Field(pattern=r"^[0-9]{6}$")]
    name: Annotated[str, Field(min_length=1, max_length=150)]
    identity: Identity = ""
    leader: bool = False


class CycleLine(Model):
    name: Annotated[str, Field(min_length=1, max_length=150)]
    stocks: list[CycleCoreStock] = Field(default_factory=list, max_length=100)


class DescriptionEdit(FormattedText):
    boundary_version: str | None = Field(default=None, max_length=64)
    confirm_boundary: bool = False
    text_fields = ("mainline", "leaders", "height", "description")
    revision: int = Field(ge=0)
    mainline: Text = ""
    leaders: Text = ""
    height: Text = ""
    description: Text
    phases: list[CyclePhase] = Field(default_factory=list)
    cycle_lines: list[CycleLine] = Field(default_factory=list, max_length=100)


class RosterStock(Model):
    identity: Identity = ""
    code: Annotated[str, Field(pattern=r"^([0-9]{6})?$")] = ""
    name: Short = ""

    @model_validator(mode="after")
    def identified(self):
        if not (self.code or self.name):
            raise ValueError("请输入代表标的的代码或名称")
        return self


class CarrierStock(RosterStock):
    leader: bool = False


class FocusEdit(Model):
    version: str = Field(max_length=64)
    change_mainline: bool = False
    start: Short
    mainline: Text
    alias: Short
    roster: Annotated[list[RosterStock], Field(max_length=100)]
    strongest: Text
    source: Literal["rank", "manual", "none"]


class ProfitGroup(FormattedText):
    text_fields = ("evidence",)
    theme: Short = ""
    form: Short = ""
    state: Choice | Literal[""] = ""
    evidence: Text = ""
    stocks: Annotated[list[CarrierStock], Field(max_length=100)] = []

    @model_validator(mode="after")
    def has_direction(self):
        if not (self.theme or self.form):
            raise ValueError("每个赚钱方向请至少填题材或赚钱形式")
        return self


class JournalEdit(FormattedText):
    text_fields = ("market", "profit")
    focus: FocusEdit | None = None
    revision: int = Field(ge=0)
    market: Text = ""
    profit: Text = ""
    groups: Annotated[list[ProfitGroup], Field(max_length=50)] = []
    state_additions: Annotated[list[Choice], Field(max_length=50)] = []


def owner(request: Request):
    try:
        return owner_id(request.headers.get("X-Review-Key"))
    except ValueError as exc:
        raise HTTPException(403, str(exc)) from exc


def with_style_band(template):
    from .emotion_v2 import STYLES
    script = (ROOT/"emotion_band.js").read_text(encoding="utf-8").replace("__STYLE_NAMES__", json.dumps(list(STYLES)))
    return template.replace("/* EMOTION_BAND_SCRIPT */", script).replace(
        "/* EMOTION_BAND_STYLE */",(ROOT/"emotion_band.css").read_text(encoding="utf-8"))


@router.get("/style-band")
def style_band(request: Request, day: date):
    from .point_preview import preview_v2
    packet = preview_v2(request.app.state.data_dir, asof=day.isoformat(), recent=20)
    return dict(styles=packet.get('styles',[]), rows=[
        dict(day=r['day'],lamps=r['lamps'],tags=r['tags'],totals=r['totals'],old=r['old'],
             missing=[sum(item[side] is None for item in r['items']) for side in (1,2)])
        for r in packet['rows']])


@router.get("/preview", response_class=HTMLResponse, include_in_schema=False)
def mood_preview(request: Request, model: Literal["six", "points", "v2"] = "six", day: date | None = None):
    snapshot = request.app.state.data_dir / "six-preview.json"
    if model in ("points","v2"):
        from .point_preview import preview, preview_v2
        root = request.app.state.data_dir
        rows = preview_v2(root, include_day=day.isoformat() if day else None) if model=="v2" else preview(root)
        if not rows["rows"]:
            raise HTTPException(404, "所选区间尚无收盘评分记录")
        template = "point_preview.html"
    else:
        if not snapshot.is_file():
            raise HTTPException(404, "本机尚未生成六维情绪预览数据")
        rows = json.loads(snapshot.read_text(encoding="utf-8"))
        template = "mood_preview.html"
    payload = json.dumps(rows, allow_nan=False).replace("<", r"\u003c")
    return with_style_band((ROOT / template).read_text(encoding="utf-8")).replace(
        "__MOOD_DATA__", payload
    )


@router.get("", response_class=HTMLResponse)
def page(request: Request, day: date | None = None):
    template = with_navigation(
        with_style_band((ROOT / "review.html").read_text(encoding="utf-8")), "review"
    )
    for slot, file in [
        ("REVIEW_STYLE", "review.css"),
        ("REVIEW_DESK", "review_desk.css"),
        ("REVIEW_WORKBENCH", "review_workbench.js"),
        ("REVIEW_CHARTS", "review_charts.js"),
        ("REVIEW_CYCLE", "review_cycle.js"),
        ("REVIEW_CHOICES", "review_choices.js"),
        ("REVIEW_BOUNDARIES", "review_boundaries.js"),
        ("REVIEW_FOCUS", "review_focus.js"),
        ("REVIEW_DAILY", "review_daily.js"),
        ("REVIEW_READING", "review_reading.js"),
        ("REVIEW_TEXT", "review_text.js"),
        ("REVIEW_PHASES", "review_phases.js"),
        ("REVIEW_JOURNAL", "review_journal.js"),
        ("REVIEW_CYCLE_LINES", "review_cycle_lines.js"),
        ("REVIEW_OUTLOOK", "review_outlook.js"),
        ("REVIEW_POOL_RANGE", "review_pool_range.js"),
        ("REVIEW_SCRIPT", "review.js"),
    ]:
        template = template.replace(
            "/* " + slot + " */", (ROOT / file).read_text(encoding="utf-8")
        )
    return HTMLResponse(
        template.replace("__TOKEN__", request.app.state.short_term.token).replace(
            "__DAY_QUERY__", "&amp;day=" + day.isoformat() if day else ""
        ),
        headers={
            "Cache-Control": "private, no-store",
            "Referrer-Policy": "same-origin",
        },
    )


def add_limit_turnover(store, series):
    if series:
        limits = limit_turnover.totals(store.path.parent)
        for row in series:
            row["limit_yuan"] = limits.get(row["day"])


def public_chart_snapshot(store, requested):
    with store.connect() as db:
        db.execute("BEGIN")
        publication = store.publication(db, requested)
        asof = publication["day"]
        series = chart_series(db, asof) if asof else []
        add_limit_turnover(store, series)
        return publication, dict(
            day=asof,
            series=series,
            score=store.get(db, "scores", asof, {}) if asof else {},
        )


@router.get("/chart", response_class=HTMLResponse)
def chart_page(
    request: Request, kind: Literal["emotion", "height"], day: date | None = None
):
    store = request.app.state.short_term.review
    publication, model = public_chart_snapshot(store, day.isoformat() if day else None)
    asof = publication["day"]
    template = with_style_band(with_appearance((ROOT / "review_chart.html").read_text(encoding="utf-8")))
    for slot, filename in (
        ("REVIEW_STYLE", "review.css"),
        ("REVIEW_CHARTS", "review_charts.js"),
    ):
        template = template.replace(
            "/* " + slot + " */", (ROOT / filename).read_text(encoding="utf-8")
        )
    title = "市场情绪" if kind == "emotion" else "市场高度"
    return HTMLResponse(
        template.replace("__TITLE__", title)
        .replace("__PUBLIC_VERSION__", publication["version"])
        .replace("__KIND__", "scorechart" if kind == "emotion" else "heightchart")
        .replace("__ASOF__", "?day=" + asof if asof else "")
        .replace(
            "__MODEL__",
            json.dumps(model, separators=(",", ":")).replace("<", "\\u003c"),
        ),
        headers={"Cache-Control": "no-store"},
    )


@router.get("/assets/echarts-5.6.0.min.js", include_in_schema=False)
def chart_library():
    return FileResponse(
        ROOT / "vendor" / "echarts-5.6.0" / "echarts.min.js",
        media_type="application/javascript",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@router.get("/score")
def day_score(request: Request, day: date):
    store = request.app.state.short_term.review
    with store.connect() as db:
        return store.get(db, "scores", day.isoformat(), {})


@router.get("/data")
def data(
    request: Request,
    day: date | None = None,
    overview: bool = False,
    market_only: bool = False,
    user=Depends(owner),
):
    store = request.app.state.short_term.review
    requested = day.isoformat() if day else None
    with store.connect() as db:
        db.execute("BEGIN")
        result = dashboard_data(
            db, user, requested, include_track=not (overview or market_only),
            range_until=latest_closed_date().isoformat(),
        )
        add_limit_turnover(store, result.get("series", []))
        result["publication"] = store.publication(db, requested)
        if market_only:
            return {k: v for k, v in result.items() if k not in ("note", "calendar", "prevPlan")}
        result["judgment_choices"] = judgment_choices(db, user)
        result["emotion_choices"] = dict(DEFAULT_EMOTIONS)
        for name, color in db.execute(
            "SELECT name,color FROM emotion_choices WHERE owner=? ORDER BY rowid", (user,)
        ):
            result["emotion_choices"].setdefault(name, EMOTION_ALIASES.get(name, color))
        result["emotion_aliases"] = EMOTION_ALIASES
        result["plan_mode_library"] = [row[0] for row in db.execute(
            "SELECT name FROM plan_mode_library WHERE owner=? ORDER BY rowid", (user,)
        )]
        if overview:
            result["archives"] = directory(db, user)
            result["boundary_version"] = boundaries.version(result["archives"])
            result["focus_context"] = review_focus.context(db, user, result["day"] or "", result["archives"])
        return result


@router.get("/version")
def public_version(request: Request, day: date | None = None):
    store = request.app.state.short_term.review
    with store.connect() as db:
        db.execute("BEGIN")
        return store.publication(db, day.isoformat() if day else None)


@router.get("/chart-data")
def chart_data(request: Request, day: date | None = None):
    pub, model = public_chart_snapshot(request.app.state.short_term.review, day.isoformat() if day else None)
    return dict(**model, publication=pub)


@router.get("/archive")
def read_archive(request: Request, start: date, user=Depends(owner)):
    with request.app.state.short_term.review.connect() as db:
        db.execute("BEGIN")
        result = archive_detail(db, user, start.isoformat())
        if result is None:
            raise HTTPException(404, "该空间没有这份周期档案")
        if result.get("cycle_lines") is None:
            result["legacy_cycle_lines"] = review_focus.legacy_cycle_lines(db, user, result, result["mainline"])
        for card in result["days"]:
            if result.get("cycle_lines") is not None:
                card["cycle_lines"] = review_focus.lines_for_day(db, card["day"], result["cycle_lines"])
                continue
            journal = card["journal"]
            # Older archives kept dated rosters. Resolve each card at its own date.
            lines = [dict(name=line["name"], stocks=[]) for line in result["legacy_cycle_lines"]]
            if not lines:
                continue
            card["cycle_lines"] = lines
            inherited = review_focus.timeline(
                db, user, card["day"], result["start"], result["end"], result["mainline"])
            if len(lines) == 1:
                lines[0]["stocks"] = inherited["roster"]
            if inherited["roster"] and journal and not journal.get("focus"):
                card["inherited_focus"] = {key: inherited[key] for key in ("start", "mainline", "alias", "roster")}
        return result


@router.post("/archive")
def edit_archive(
    start: date,
    body: DescriptionEdit,
    user=Depends(owner),
    app=Depends(authenticated_write),
):
    with app.review.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            ds = start.isoformat()
            before = None
            if body.boundary_version is not None:
                before = boundaries.checked_directory(db, user, body.boundary_version)
            fields = body.model_fields_set - {"revision", "description", "boundary_version", "confirm_boundary"}
            rename = [] if "cycle_lines" in fields else review_focus.rename_preview(db, user, ds, body)
            values = body.model_dump(mode="json", include=fields)
            if "cycle_lines" in fields:
                for line in values["cycle_lines"]:
                    for stock in line["stocks"]:
                        for key in ("identity", "leader"):
                            if not stock[key]:
                                del stock[key]
            revision = save_description(db, user, ds, body.revision, body.description, values)
            if before is not None and not body.confirm_boundary:
                changes = boundaries.impact(db, before, directory(db, user), ds) + rename
                if changes:
                    db.rollback()
                    return dict(preview=changes)
            return dict(revision=revision)
        except KeyError as exc:
            raise HTTPException(404, "该空间没有这份周期档案") from exc
        except Conflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc


@router.get("/archive/theme-strength")
def archive_theme_strength(request: Request, start: date, day: date, user=Depends(owner)):
    with request.app.state.short_term.review.connect() as db:
        try:
            db.execute("BEGIN")
            return cycle_theme_ranking(db, user, start.isoformat(), day.isoformat())
        except KeyError as exc:
            raise HTTPException(404, "未找到周期档案") from exc


@router.post("/archive/theme-strength")
def fill_archive_theme_strength(start: date, day: date, session: date, user=Depends(owner),
                               app=Depends(authenticated_write)):
    ds = session.isoformat()
    with app.review.connect() as db:
        try:
            ranking = cycle_theme_ranking(db, user, start.isoformat(), day.isoformat())
        except KeyError as exc:
            raise HTTPException(404, "未找到周期档案") from exc
    if ds not in ranking["missing"]:
        return ranking
    stamp = now()
    if session > stamp.date() or (session == stamp.date() and stamp.hour < 15):
        raise HTTPException(409, "该交易日尚未收盘")
    try:
        rows = app.engine.source.fetch_strength_board(ds)
    except SourceError as exc:
        raise HTTPException(503, "开盘啦当日强度榜暂时无法取得") from exc
    if not strength_board(rows):
        raise HTTPException(503, "开盘啦当日强度榜数据不完整")
    with app.review.connect() as db:
        db.execute("INSERT OR IGNORE INTO kpl_strength_boards VALUES(?,?)", (ds, json.dumps(rows, ensure_ascii=False)))
        return cycle_theme_ranking(db, user, start.isoformat(), day.isoformat())


@router.get("/archive/history")
def archive_history(request: Request, start: date, user=Depends(owner)):
    with request.app.state.short_term.review.connect() as db:
        return description_versions(db, user, start.isoformat())


@router.get("/journal")
def read_journal(request: Request, day: date, user=Depends(owner)):
    store = request.app.state.short_term.review
    ds = day.isoformat()
    with store.connect() as db:
        record = store.notes(db, user, ds, since=ds).get(ds, {})
        return dict(
            revision=record.get("rev", 0),
            journal=record.get("journal", {}),
            states=judgment_choices(db, user)["states"],
            assessment=record.get("node", {}).get("assessment", ""),
        )


@router.get("/daily/history")
def daily_history(request: Request, day: date, user=Depends(owner)):
    versions = []
    with request.app.state.short_term.review.connect() as db:
        rows = db.execute("SELECT rev,stamp,body FROM notes WHERE owner=? AND day=? ORDER BY rev",
                          (user, day.isoformat()))
        for rev, stamp, body in rows:
            note = json.loads(body)
            node = note.get("published_node") or note.get("node", {})
            content = dict(node=node if node.get("confirmed") else {}, journal=note.get("journal", {}))
            if any(content.values()) and (not versions or content != versions[-1]["content"]):
                versions.append(dict(rev=rev, stamp=stamp, content=content))
    return versions[::-1]


@router.get("/journal/history")
def journal_history(request: Request, day: date, user=Depends(owner)):
    with request.app.state.short_term.review.connect() as db:
        return [
            dict(rev=r[0], stamp=r[1], journal=json.loads(r[2]))
            for r in db.execute(
                """
            SELECT min(rev),json_extract(body,'$.journal.stamp'),json_extract(body,'$.journal')
            FROM notes WHERE owner=? AND day=? AND json_type(body,'$.journal')='object'
            GROUP BY json_extract(body,'$.journal') ORDER BY min(rev) DESC""",
                (user, day.isoformat()),
            )
        ]


@router.get("/journal/stocks")
def stock_choices(request: Request, day: date, q: Short = "", user=Depends(owner)):
    service = request.app.state.short_term
    with service.review.connect() as db:
        prices = day_quotes(db, day.isoformat())
    query = q.strip().casefold()
    names = {code: row.get("name") or code for code, row in prices.items()
             if query in code or query in (row.get("name") or "").casefold()}
    if query:
        # Directory matches identify securities even on days with a partial price pool.
        for row in service.registry.search(query):
            code = row["code"]
            dated_name = prices.get(code, {}).get("name")
            names[code] = dated_name if dated_name and dated_name != code else row["name"]
    codes = sorted(names, key=lambda code: (
        query not in (code, names[code].casefold()), not code.startswith(query),
        code not in prices, code))
    return [dict(code=code, name=names[code]) for code in codes[:30]]


def direction_key(group):
    stocks = tuple(sorted((s.get("code") or s["name"], stock_identity(s)) for s in group["stocks"]))
    return (group["theme"], group["form"], group.get("state", ""), group["evidence"].strip(), stocks)


def journal_prices(db, ds, old):
    # Only this day's journal can fill a missing quote, e.g. when a
    # representative is promoted after the local price pool was pruned.
    prices = day_quotes(db, ds)
    saved = defaultdict(set)
    baskets = [g["stocks"] for g in old.get("groups", [])]
    baskets.append(old.get("focus", {}).get("roster", []))
    for rows in baskets:
        for s in rows:
            if s.get("code") and s.get("change") is not None:
                saved[s["code"]].add((s.get("name"), s["change"]))
    for code, values in saved.items():
        quote = prices.get(code, {})
        if quote.get("change") is None and len(values) == 1:
            name, change = next(iter(values))
            if not quote.get("name") or name == quote["name"]:
                prices[code] = dict(quote, name=name, change=change)
    return prices


def prepare_journal(db, user, ds, body, old, revision, stamp, *, focus=None, prices=None):
    value = body.model_dump(exclude={"revision", "state_additions", "focus"})
    if focus is not None:
        value["focus"] = focus
    elif any("identity" in s for g in old.get("groups", []) for s in g["stocks"]):
        raise Conflict("此日已保存标的身份，请在新版当日复盘中编辑")
    if value["groups"]:
        saved_stocks = (s for group in old.get("groups", []) for s in group["stocks"])
        attach_stock_quotes(value["groups"], prices if prices is not None else journal_prices(db, ds, old),
                            saved_stocks=saved_stocks)
    keep_formats(value, old)
    previous_groups = defaultdict(list)
    for group in old.get("groups", []):
        previous_groups[group["theme"], group["form"], group["evidence"]].append(group)
    for submitted, group in zip(body.groups, value["groups"]):
        matches = previous_groups[group["theme"], group["form"], group["evidence"]]
        previous = matches.pop(0) if matches else {}
        prior_stocks = {(s.get("code"), s.get("name")): s for s in previous.get("stocks", [])}
        for item, stock in zip(submitted.stocks, group["stocks"]):
            if "identity" not in item.model_fields_set:
                stock.pop("identity")
            if "identity" in stock or not stock["leader"]:
                stock.pop("leader")
            saved = prior_stocks.get((stock["code"], stock["name"]))
            if saved:
                # Re-submitting an unchanged direction is not a quote refresh.
                stock["change"] = saved.get("change")
        keep_formats(group, previous)
        if "state" not in submitted.model_fields_set:
            group["state"] = previous.get("state", "")
        if not group["state"]:
            group.pop("state")
    # Older clients cannot distinguish a renamed direction from a removal.
    if "state_additions" not in body.model_fields_set and any(
        g.get("state") for remaining in previous_groups.values() for g in remaining
    ) and not any("state" in g.model_fields_set for g in body.groups):
        raise Conflict("此记录含今日状态，请刷新页面后再编辑，避免丢失状态")
    prior = {"market": "", "profit": "", "groups": [], **old}
    prior.pop("stamp", None)
    if value == prior:
        return old
    if revision != body.revision:
        raise Conflict("当日日评已更新，请保留草稿并核对最新版本")
    # Keep legacy duplicates editable, but do not allow another copy.
    counts = Counter(map(direction_key, old.get("groups", [])))
    for key, count in Counter(map(direction_key, value["groups"])).items():
        if count > max(1, counts[key]):
            raise ValueError(f"「{key[0] or key[1]}」方向重复，请移除新增项，直接编辑原方向。")
    selected = {g["state"] for g in value["groups"] if g.get("state")}
    if selected:
        additions = [s for s in body.state_additions if s in selected]
        register_choices(db, user, JudgmentAdditions(states=additions))
        if not selected.issubset(judgment_choices(db, user)["states"]):
            raise ValueError("请先添加今日状态")
    value["stamp"] = stamp.isoformat()
    return value


class DailyEdit(Model):
    node: Node
    journal: JournalEdit
    boundary: NodeBoundary
    promote_codes: list[Annotated[str, Field(pattern=r"^[0-9]{6}$")]] = Field(default_factory=list, max_length=100)
    confirm_boundary: bool = False
    additions: JudgmentAdditions = JudgmentAdditions()
    emotion_additions: Annotated[dict[Choice, EmotionColor], Field(max_length=100)] | None = None


@router.post("/daily")
def submit_daily(day: date, body: DailyEdit, user=Depends(owner), app=Depends(authenticated_write)):
    store, ds, stamp = app.review, day.isoformat(), now()
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            if day > stamp.date() or not db.execute("SELECT 1 FROM sessions WHERE day=?", (ds,)).fetchone():
                raise ValueError("只能为已到的交易日填写复盘")
            record = store.notes(db, user, ds, since=ds).get(ds, {})
            revision = record.pop("rev", 0)
            record.pop("stamp", None)
            if body.journal.revision != revision:
                raise Conflict("另一处已修改，请核对最新复盘")
            before = boundaries.checked_directory(db, user, body.boundary.version)
            node = body.node.model_dump()
            if not node["confirmed"] or node["start"] != (body.boundary.level == 1):
                raise ValueError("请核对复盘日与节点层级")
            for key in ("tags", "forms", "carriers"):
                node[key] = list(dict.fromkeys(filter(None, node[key])))
            save_choices(db, user, node, record.get("node", {}), body.additions, body.emotion_additions)
            old = record.get("journal", {})
            prices = journal_prices(db, ds, old) if body.journal.groups or body.journal.focus else {}
            focus, preview, initialize = review_focus.prepare(db, user, ds, before, body, old, prices)
            journal = prepare_journal(db, user, ds, body.journal, old, revision, stamp, focus=focus, prices=prices)
            # Leave plan, origins and opportunities exactly as last saved.
            updated = dict(record, node=node, published_node=node, unified_daily=True)
            if journal:
                updated["journal"] = journal
            if updated != record:
                restore_plan_publication(db, user, ds, updated)
                revision = store.write(db, user, ds, revision, updated)
            if initialize:
                review_focus.register_mainline(db, user, focus["start"], initialize)
            boundaries.update_stage(db, user, ds, body.boundary)
            if body.promote_codes:
                review_focus.promote_representatives(db, user, ds, journal or {}, body.promote_codes,
                                                     directory(db, user), app.registry)
            if not body.confirm_boundary:
                changes = boundaries.impact(db, before, directory(db, user), ds) + preview
                if changes:
                    db.rollback()
                    return dict(preview=changes)
            return dict(revision=revision, node=node, journal=journal)
        except Conflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc


@router.post("/journal")
def edit_journal(
    day: date, body: JournalEdit, user=Depends(owner), app=Depends(authenticated_write)
):
    store, ds, stamp = app.review, day.isoformat(), now()
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if (
            day > stamp.date()
            or not db.execute("SELECT 1 FROM sessions WHERE day=?", (ds,)).fetchone()
        ):
            raise HTTPException(422, "只能为已到的交易日填写复盘")
        record = store.notes(db, user, ds, since=ds).get(ds, {})
        restore_plan_publication(db, user, ds, record)
        revision = record.pop("rev", 0)
        record.pop("stamp", None)
        try:
            if body.focus or record.get("unified_daily"):
                raise Conflict("此日已使用当日复盘，请刷新页面后统一编辑")
            old = record.get("journal", {})
            value = prepare_journal(db, user, ds, body, old, revision, stamp)
            if value == old:
                return dict(revision=revision, journal=old)
            record["journal"] = value
            return dict(
                revision=store.write(db, user, ds, revision, record), journal=value
            )
        except Conflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc


@router.get("/theme")
def theme(request: Request, day: date, name: str):
    with request.app.state.short_term.review.connect() as db:
        return detail(db, day.isoformat(), name)


@router.get("/pool")
def pool(request: Request, day: date, revision: int | None = None):
    with request.app.state.short_term.review.connect() as db:
        ds = day.isoformat()
        versions = [
            dict(r)
            for r in db.execute(
                "SELECT revision,stamp FROM pool_versions WHERE day=? ORDER BY revision DESC",
                (ds,),
            )
        ]
        if revision is None:
            fact = request.app.state.short_term.review.get(db, "facts", ds, {})
        else:
            row = db.execute(
                "SELECT body FROM pool_versions WHERE day=? AND revision=?",
                (ds, revision),
            ).fetchone()
            if not row:
                raise HTTPException(404, "该日无此名单版本")
            fact = json.loads(row["body"])
        return dict(
            stocks=fact.get("stocks", []),
            complete=bool(fact.get("complete")),
            versions=versions,
        )


@router.post("/node-quotes")
def refill_pool(day: date, start: date, user=Depends(owner), app=Depends(authenticated_write),
                scope: Literal["quotes", "range", "all"] = "quotes",
                begin: date | None = None, end: date | None = None):
    last_close = latest_closed_date()
    if day > last_close:
        raise HTTPException(422,"只能补取已收盘的观察日")
    if end and end > last_close:
        raise HTTPException(422,"区间结束日须已收盘")
    try:
        if (begin is None) != (end is None) or (begin and scope == "quotes"):
            raise ValueError("请选择完整的涨幅区间")
        interval = (begin.isoformat(), end.isoformat()) if begin else None
        return app.node_quotes.refill(user, day.isoformat(), start.isoformat(), scope, interval)
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc
    except Conflict as exc:
        raise HTTPException(409,str(exc)) from exc


@router.get("/plan/history")
def submitted_plans(request: Request, day: date, user=Depends(owner)):
    with request.app.state.short_term.review.connect() as db:
        return plan_versions(db, user, day.isoformat())[::-1]


@router.get("/history")
def versions(request: Request, day: date, user=Depends(owner)):
    with request.app.state.short_term.review.connect() as db:
        rows = db.execute(
            "SELECT rev,stamp,body FROM notes WHERE owner=? AND day=? ORDER BY rev DESC LIMIT 100",
            (user, day.isoformat()),
        ).fetchall()
        history = [dict(revision=r[0], stamp=r[1], note=load_note(r[2])) for r in rows]
        publication, publication_rev = None, None
        if history and "published_plan" not in history[-1]["note"]:
            previous = plan_publication(db, user, day.isoformat(), before_rev=history[-1]["revision"])
            if previous:
                publication, publication_rev = previous["plan"], previous["revision"]
        for item in reversed(history):
            note = item["note"]
            if "published_plan" in note:
                publication, publication_rev = note["published_plan"], note.get("published_plan_revision")
                continue
            if note.get("plan", {}).get("confirmed"):
                publication, publication_rev = plan_snapshot(note["plan"]), item["revision"]
            note["published_plan"], note["published_plan_revision"] = publication, publication_rev
        return history


def keep_legacy_positions(previous, inputs, rows):
    """Restore sizing that a four-field editor could not see or round-trip."""
    if not any(row.get("position") for row in previous):
        return

    def visible_fields(row):
        return tuple(row.get(field, "") for field in ("stock", "mode", "reason", "condition"))

    # A position-only draft looks empty to the previous web editor. Its save
    # routine filters such rows out even when editing an unrelated note.
    hidden = [
        (i, row) for i, row in enumerate(previous)
        if row.get("position") and not any(visible_fields(row))
    ]
    omitted = {i for i, item in enumerate(inputs) if "position" not in item.model_fields_set}
    if omitted:
        old_groups = defaultdict(list)
        new_groups = defaultdict(list)
        for row in previous:
            old_groups[visible_fields(row)].append(row.get("position", ""))
        for index, row in enumerate(rows):
            new_groups[visible_fields(row)].append(index)

        # Stock name and row index alone cannot identify same-stock alternatives.
        # A missing old key together with a new unsized key may mean an edit.
        added_without_size = any(visible_fields(rows[i]) not in old_groups for i in omitted)
        for key, positions in old_groups.items():
            if not any(key) or not any(positions):
                continue
            indices = new_groups.get(key, [])
            if not indices:
                if added_without_size:
                    raise Conflict("旧版页面无法核对已编辑机会的适配仓位，请用新版复盘页保存")
                continue
            missing = omitted.intersection(indices)
            if not missing:
                continue
            mixed_sizes = len(missing) < len(indices)
            if len(indices) != len(positions) or (mixed_sizes and len(set(positions)) > 1):
                raise Conflict("旧版页面无法区分相同交易机会的适配仓位，请用新版复盘页保存")
            for index, position in zip(indices, positions):
                if index in missing:
                    rows[index]["position"] = position

    if hidden and not any(not any(visible_fields(row)) and row.get("position") for row in rows):
        for index, old_row in hidden:
            rows.insert(index, old_row)


def judgment_choices(db, user):
    result = {kind: list(values) for kind, values in DEFAULT_CHOICES.items()}
    for kind, name in db.execute(
        "SELECT kind,name FROM judgment_choices WHERE owner=? ORDER BY rowid", (user,)
    ):
        if name not in DEFAULT_CHOICES[kind]:
            result[kind].append(name)
    return result


def register_choices(db, user, additions):
    if any(name in ("待标注", "＋ 新增状态") for name in additions.states):
        raise ValueError("请使用其他状态名称")
    db.executemany(
        "INSERT OR IGNORE INTO judgment_choices(owner,kind,name) VALUES(?,?,?)",
        [(user, kind, name) for kind, names in additions.model_dump().items()
         for name in names if name not in DEFAULT_CHOICES[kind]],
    )


def save_choices(db, user, node, old, additions, emotions=None):
    if emotions is None:
        # The older editor only shows the original twelve moods.
        for i, name in enumerate(old.get("tags", [])):
            if name in DEFAULT_EMOTIONS:
                continue
            if name not in node["tags"]:
                node["tags"].insert(i, name)
            if name in old.get("links", {}):
                node["links"].setdefault(name, old["links"][name])
        if len(node["tags"]) > 100:
            raise Conflict("此记录含其他当日状态，请刷新页面核对")
    else:
        db.executemany(
            "INSERT OR IGNORE INTO emotion_choices(owner,name,color) VALUES(?,?,?)",
            [(user, name, EMOTION_ALIASES.get(name, color))
             for name, color in emotions.items() if name not in DEFAULT_EMOTIONS],
        )
    if additions is None:
        # Older editors cannot render custom checkboxes or state options.
        for name in old.get("forms", []):
            if name not in DEFAULT_CHOICES["forms"] and name not in node["forms"]:
                node["forms"].append(name)
        for theme, state in old.get("theme_states", {}).items():
            if state not in DEFAULT_CHOICES["states"]:
                node["theme_states"].setdefault(theme, state)
    else:
        register_choices(db, user, additions)
    custom = set(node["theme_states"].values()).difference(
        DEFAULT_CHOICES["states"], old.get("theme_states", {}).values()
    )
    if custom and not custom.issubset(judgment_choices(db, user)["states"]):
        raise ValueError("请先添加题材状态")


@router.post("/note")
def save(
    request: Request,
    day: date,
    body: Save,
    user=Depends(owner),
    app=Depends(authenticated_write),
):
    stamp = now()
    ds = day.isoformat()
    note = body.note.model_dump(mode="json")
    for key in ["tags", "carriers", "forms"]:
        note["node"][key] = list(dict.fromkeys(filter(None, note["node"][key])))
    try:
        store = app.review
        # Validate and write under the same lock, including the dates of referenced nodes.
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM sessions WHERE day=?", (ds,)).fetchone():
                raise ValueError("该交易日尚未经核验")
            notes = store.notes(db, user, ds)
            old = notes.get(ds, {})
            if body.boundary is not None:
                if not note["node"]["confirmed"] or note["node"]["start"] != (body.boundary.level == 1):
                    raise ValueError("请明确提交当日判断与节点层级")
                before = boundaries.checked_directory(db, user, body.boundary.version)
            save_choices(db, user, note["node"], old.get("node", {}), body.judgment_additions)
            if old.get("unified_daily"):
                if body.boundary or ("node" in body.note.model_fields_set and note["node"] != old["node"]):
                    raise Conflict("此日已使用当日复盘，请刷新页面后统一编辑")
                note.update(node=old["node"], unified_daily=True)
            previous_plan = old.get("plan", {})
            # Preserve plan fields that the writing client did not send.
            # An explicitly empty value clears the corresponding field.
            outlook_fields = ("node_expectation", "market_outlook", "mainlines", "selected_modes")
            for field in ("trade_ideas", "actions", *outlook_fields):
                if (
                    (field not in body.note.plan.model_fields_set
                     or (field in outlook_fields and body.plan_outlook_version == 1))
                    and field in previous_plan
                ):
                    note["plan"][field] = previous_plan[field]
            editable_holdings = body.trade_idea_fields_version >= 3 and "holdings" in body.note.plan.model_fields_set
            if not editable_holdings:
                note["plan"]["holdings"] = previous_plan.get("holdings", [])
            if body.trade_idea_fields_version == 1 and "trade_ideas" in body.note.plan.model_fields_set:
                keep_legacy_positions(
                    previous_plan.get("trade_ideas", []),
                    body.note.plan.trade_ideas,
                    note["plan"]["trade_ideas"],
                )
            restore_plan_publication(db, user, ds, old)
            published_plan = old.get("published_plan")
            if published_plan:
                published_plan = plan_snapshot(published_plan)
            publication_rev = old.get("published_plan_revision")
            plan = note["plan"]
            if "plan" not in body.note.model_fields_set:
                if body.plan_action == "confirm":
                    raise ValueError("缺少待提交的交易计划")
                plan = note["plan"] = {**plan, **previous_plan}
            candidate = plan_snapshot(plan)
            plan["mainlines"] = candidate["mainlines"]
            plan["selected_modes"] = candidate["selected_modes"] = list(dict.fromkeys(
                name.strip() for name in plan["selected_modes"] if name.strip()
            ))
            # Older editors explicitly set confirmed on submission and clear it when editing.
            submitting = body.plan_action == "confirm" or (
                body.plan_action is None and plan.get("confirmed") and "plan" in body.note.model_fields_set
            )
            if submitting:
                if (body.plan_outlook_version == 1 and
                    any(candidate[k] != plan_snapshot(published_plan or {})[k] for k in outlook_fields)):
                    raise Conflict("盘面预案有待确认的修改，请在新版复盘页核对后提交")
                # Older editors can echo holdings through an object spread even
                # though they never rendered them for the owner to confirm.
                if (not editable_holdings
                        and plan["holdings"] != (published_plan or {}).get("holdings", [])):
                    raise Conflict("持仓预案有待确认的修改，请在新版复盘页核对后提交")
                plan["confirmed"] = True
                if candidate != published_plan:
                    published_plan = candidate
                    publication_rev = old.get("rev", 0) + 1
            else:
                plan["confirmed"] = bool(plan.get("confirmed") and candidate == published_plan)
            note["published_plan"] = published_plan
            note["published_plan_revision"] = publication_rev
            if "journal" in old:
                note["journal"] = old["journal"]
            if day > stamp.date():
                if (
                    note["node"]["confirmed"]
                    or note["node"]["start"]
                    or note["plan"]["confirmed"]
                    or any(
                        t["state"] != "候选"
                        or t["executed"]
                        or any(
                            t.get(k) is not None
                            for k in ("sim_in", "sim_out", "real_in", "real_out")
                        )
                        for t in note["opportunities"]
                    )
                ):
                    raise ValueError("未来交易日仅可提前登记候选及计划草稿")
            # Autosaved edits do not move a confirmed historical boundary until confirmed again.
            published = old.get("published_node") or (
                old.get("node", {}) if old.get("node", {}).get("confirmed") else {}
            )
            note["published_node"] = (
                note["node"] if note["node"]["confirmed"] else published
            )
            if (body.boundary is None
                    and bool(published.get("start")) != bool(note["published_node"].get("start"))):
                review_focus.guard_legacy_boundary(db, user, ds)
            notes[ds] = note
            nodes = dict(node_lookup(notes, ds))
            for name, d in note["origins"].items():
                if d and d not in nodes and old.get("origins", {}).get(name) != d:
                    raise ValueError("手选来源须为当日或以前的有效起点")
            target = note["plan"]["target"]
            _, upcoming = store.neighbors(db, ds)
            if target and target <= ds:
                raise ValueError("计划目标必须晚于复盘日")
            if note["plan"]["confirmed"] and (not upcoming or target != upcoming):
                raise ValueError("下一交易日尚未核实，计划可先存为草稿")
            old_trades = {trade_key(t): t for t in old.get("opportunities", [])}
            seen = set()
            for t in note["opportunities"]:
                k = trade_key(t)
                if k in seen:
                    raise ValueError("当日同模式版本与股票重复")
                seen.add(k)
                previous = old_trades.get(k, {})
                t["registered"] = previous.get("registered", stamp.isoformat())
                t["rule_at"] = previous.get("rule_at", t["registered"])
                if previous and (previous["rule"], previous["exit_rule"]) != (
                    t["rule"],
                    t["exit_rule"],
                ):
                    t["rule_at"] = stamp.isoformat()
                t["trigger_at"] = previous.get("trigger_at")
                if t["state"] in ("已触发可成交", "不可成交") and not t["trigger_at"]:
                    t["trigger_at"] = stamp.isoformat()
                if t["rule"] and t["exit_rule"]:
                    db.execute(
                        "INSERT OR IGNORE INTO modes VALUES(?,?,?,?,?)",
                        (user, t["mode"], t["version"], t["rule"], t["exit_rule"]),
                    )
                    rules = db.execute(
                        "SELECT entry_rule,exit_rule FROM modes WHERE owner=? AND name=? AND version=?",
                        (user, t["mode"], t["version"]),
                    ).fetchone()
                    if tuple(rules) != (t["rule"], t["exit_rule"]):
                        raise ValueError(
                            "该模式版本已有固定进出规则，修改规则请使用新版本"
                        )
                t["environment"] = previous.get("environment", [])
                if not previous:
                    confirmed = [
                        x
                        for d, x in notes.items()
                        if d < ds
                        and x.get("node", {}).get("confirmed")
                        and x.get("stamp", "") <= stamp.isoformat()
                    ]
                    t["environment"] = (
                        confirmed[-1]["node"]["tags"] if confirmed else []
                    )
            revision = store.write(db, user, ds, body.revision, note)
            if body.boundary is not None:
                boundaries.update_stage(db, user, ds, body.boundary)
                if not body.confirm_boundary:
                    changes = boundaries.impact(db, before, directory(db, user), ds)
                    if changes:
                        db.rollback()
                        return dict(preview=changes)
            db.executemany("INSERT OR IGNORE INTO plan_mode_library(owner,name) VALUES(?,?)",
                           [(user, name) for name in body.plan_mode_additions if name])
            result = dict(revision=revision, published_plan=published_plan, published_plan_revision=publication_rev)
            if submitting:
                result["plan_version"] = len(plan_versions(db, user, ds))
            return result
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def trade_key(t):
    return (t["mode"], t["version"], t["code"])


@router.get("/modes")
def modes(request: Request, user=Depends(owner)):
    with request.app.state.short_term.review.connect() as db:
        return [
            dict(r)
            for r in db.execute(
                "SELECT name,version,entry_rule,exit_rule FROM modes WHERE owner=? ORDER BY name,version",
                (user,),
            )
        ]


def net(t, prefix):
    entry, exited, fee = (t.get(prefix + k) for k in ("_in", "_out", "_cost"))
    if entry and exited and fee is not None:
        return (exited - entry - fee) / entry * 100
    return None


@router.get("/stats")
def stats(
    request: Request,
    user=Depends(owner),
    start: date | None = None,
    end: date | None = None,
    mode: str = "",
    theme: str = "",
    environment: str = "",
    carrier: str = "",
):
    with request.app.state.short_term.review.connect() as db:
        notes = request.app.state.short_term.review.notes(db, user)
    rows = []
    for day, n in notes.items():
        if (start and day < start.isoformat()) or (end and day > end.isoformat()):
            continue
        for t in n.get("opportunities", []):
            if mode and mode != t["mode"] + " / " + t["version"]:
                continue
            if theme and t["theme"] != theme or carrier and carrier != t["carrier"]:
                continue
            if environment and environment not in t.get("environment", []):
                continue
            eligible = t["state"] == "已触发可成交"
            before = (
                t.get("rule_at", t["registered"])[:16] <= day + "T15:00"
                and t["source"] != "盘后补记"
                and (t["source"] != "事前计划" or t["registered"][:16] < day + "T09:15")
            )
            rows.append(
                dict(
                    day=day,
                    **t,
                    eligible=eligible,
                    prospective=before,
                    sim=net(t, "sim")
                    if before and eligible and t["rule"] and t["exit_rule"]
                    else None,
                    real=net(t, "real") if t["executed"] else None,
                )
            )

    def metric(key):
        vals = [r[key] for r in rows if r[key] is not None]
        return dict(
            count=len(vals),
            wins=sum(x > 0 for x in vals),
            flat=sum(x == 0 for x in vals),
            loss=sum(x < 0 for x in vals),
            mean=sum(vals) / len(vals) if vals else None,
        )

    return dict(
        rows=rows,
        sim=metric("sim"),
        real=metric("real"),
        eligible=sum(r["eligible"] for r in rows),
        executed=sum(r["executed"] for r in rows),
    )
