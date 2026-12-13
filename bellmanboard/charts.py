"""Chart components: bars, lines, a donut, shift bars, KPI strips.

Pure rendering -- no database, no routes, no business rules.  A page
hands in the figures it already has (stats.py / insights.py counted
them) and gets compact server-rendered HTML/SVG back.  Panel pages run
no script at all (CSP ``script-src 'none'``, the owner's architecture
rule), so the interaction is CSS alone:

- a line chart carries one invisible column per day; hovering,
  tapping or tabbing to it lights the vertical guide, the point of
  every series that day and one tooltip with all the exact values;
- legend entries are real checkboxes, so a series switches off and on
  with the mouse, a tap or the keyboard -- its line, its points and
  its tooltip rows together;
- bars, donut segments and shift-bar pieces carry the same tooltip
  on hover and on focus.

Axes are HTML, only the lines themselves are SVG (stretched to the
card, strokes unscaled), so tick labels stay real text at every width
instead of shrinking with a viewBox on a phone.  Tooltips are clamped
inside their chart with container units, never past the card's edge.
Every name and label is escaped here; a person's colour is the one
the caller passes in, so an employee keeps their colour everywhere.
"""
import itertools
import math
import re

from . import helptips, i18n
from .i18n import _
from .web import esc

BLUE = "#2f5aa8"
_UID = itertools.count(1)
_MONTHS = ("January", "February", "March", "April", "May", "June",
           "July", "August", "September", "October", "November",
           "December")
_MONTHS_SHORT = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul",
                 "Aug", "Sep", "Oct", "Nov", "Dec")
_DAY = re.compile(r"^(?:(\d{4})-)?(\d{2})-(\d{2})$")
_COLOUR = re.compile(r"^#[0-9a-fA-F]{3,8}$|^var\(--[a-z-]+\)$")


def colour(value, fallback=BLUE):
    """A colour safe to put in a style: a hex or one of our variables,
    anything else (a forged account colour) falls back."""
    value = str(value or "")
    return value if _COLOUR.match(value) else fallback


def fmt(value):
    """A figure for a person: 1,234 / 1 234, 42, 2.1 -- never 42.0
    and never a long float."""
    if value is None:
        return "—"
    if isinstance(value, str):
        return value
    number = float(value)
    if number == int(number):
        text = "{:,}".format(int(number))
    else:
        text = "{:,.1f}".format(number)
    if i18n.get_lang() == "fr":
        text = text.replace(",", " ").replace(".", ",")
    return text


def _with_unit(value, unit):
    text = fmt(value)
    if not unit or text == "—":
        return text
    return text + unit if unit.startswith(("%", "/")) else \
        "%s %s" % (text, unit)


def day_short(day):
    """'2026-12-08' or '12-08' -> '8 Dec'; anything else as it is."""
    m = _DAY.match(str(day))
    if not m:
        return str(day)
    return "%d %s" % (int(m.group(3)),
                      _(_MONTHS_SHORT[int(m.group(2)) - 1]))


def day_long(day):
    """'2026-12-08' -> '8 December 2026' for a tooltip title."""
    m = _DAY.match(str(day))
    if not m:
        return str(day)
    text = "%d %s" % (int(m.group(3)), _(_MONTHS[int(m.group(2)) - 1]))
    return "%s %s" % (text, m.group(1)) if m.group(1) else text


def empty(text=None):
    return '<div class="bb-empty">%s</div>' % esc(
        text or _("Nothing found."))


# ---------------------------------------------------------------- tooltip

def tooltip(title, rows=(), note=""):
    """The one tooltip of the product: a title, then a row per series
    (colour dot, name, exact value on the right), then a quiet note.
    Rows are (colour, name, value) or (colour, name, value, css class)
    -- the class lets a legend switch hide its own row too."""
    lines = []
    for row in rows:
        dot, name, value = row[0], row[1], row[2]
        cls = " " + row[3] if len(row) > 3 and row[3] else ""
        lines.append(
            '<span class="bb-tip-row%s"><i style="background:%s"></i>'
            '<span class="bb-tip-nm">%s</span><b>%s</b></span>'
            % (cls, colour(dot), esc(name), esc(value)))
    if note:
        lines.append('<span class="bb-tip-note">%s</span>' % esc(note))
    return ('<span class="bb-tip" role="tooltip">'
            '<span class="bb-tip-t">%s</span>%s</span>'
            % (esc(title), "".join(lines)))


# ------------------------------------------------------------------- bars

def bar_chart(rows, unit="", share=False, top=None, measure=""):
    """Thin rounded bars, one measure.  rows: (name, value, colour);
    the caller sorts.  `top` fixes the scale (100 for a percent, so a
    60 % bar does not pretend to be full); `share` adds each row's
    share of the rows' total to the tooltip -- only where the rows
    really are parts of one whole."""
    rows = list(rows)
    if not rows:
        return empty()
    values = [v for _n, v, _c in rows if v is not None]
    scale = top or (max(values) if values else 0) or 1
    total = sum(values)
    out = []
    for name, value, dot in rows:
        frac = 0.0 if value is None else max(0.0, min(1.0, value / scale))
        note = ""
        if share and total and value is not None:
            note = _("%s%% of the total") % fmt(round(100.0 * value / total))
        tip = tooltip(name, [(dot, measure or _("Value"),
                              _with_unit(value, unit))], note)
        out.append(
            '<div class="bb-bar" tabindex="0" style="--f:%.3f" '
            'aria-label="%s"><span class="bb-bar-nm">%s</span>'
            '<span class="bb-bar-tr"><span class="bb-bar-fl" '
            'style="width:%.1f%%;background:%s"></span></span>'
            '<span class="bb-bar-vl">%s</span>%s</div>'
            % (0.34 + 0.5 * frac,
               esc("%s: %s" % (name, _with_unit(value, unit))),
               esc(name), 100.0 * frac, colour(dot),
               esc(_with_unit(value, unit) if unit in ("%", "min", "h")
                   else fmt(value)), tip))
    return '<div class="bb-bars">%s</div>' % "".join(out)


# ------------------------------------------------------------------ lines

def _nice_step(raw):
    power = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    for step in (1, 2, 2.5, 5, 10):
        if raw <= step * power:
            return step * power
    return 10 * power


def _scale(values, floor=None, reference=None, ceiling=None):
    """(low, high, ticks): a calm axis of four to six round ticks.
    Counts start at zero; a measure that lives far from zero (a useful
    time of 62-78 %) is zoomed to where it lives, with the axis saying
    so in plain figures.  A reference line is always on the chart, and
    a ceiling (100 for a score) stays the top even on a quiet day, so
    one day at 89 % never gets an axis that ends at 89."""
    lo_data, hi_data = float(min(values)), float(max(values))
    if lo_data == hi_data == 0 and reference is None and ceiling is None:
        return 0.0, 1.0, [0.0, 1.0]
    if reference is not None:
        hi_data = max(hi_data, reference)
        lo_data = min(lo_data, reference)
    if hi_data - lo_data < 0.08 * max(1.0, abs(hi_data)):
        pad = max(1.0, abs(hi_data) * 0.08)
        lo_data, hi_data = lo_data - pad, hi_data + pad
        if reference is not None and hi_data > reference >= max(values):
            hi_data = float(reference)
    zoomed = floor is None and lo_data > 0 and \
        hi_data - lo_data < 0.6 * hi_data
    low = float(floor) if floor is not None else \
        lo_data if (zoomed or lo_data < 0) else 0.0
    high = float(ceiling) if ceiling is not None and \
        max(values) <= ceiling else hi_data
    if all(float(v) == int(v) for v in values) and high - low <= 6 \
            and floor is None:
        low, high = math.floor(low), math.ceil(high)
        return float(low), float(high), [float(t) for t in
                                         range(low, high + 1)]
    # the round step whose axis wastes the least room, 4-6 ticks
    best = None
    base = _nice_step((high - low) / 4.0)
    for step in (base / 2.5, base / 2, base, base * 2):
        lo = low if floor is not None else math.floor(low / step) * step
        hi = math.ceil((high - lo) / step - 1e-9) * step + lo
        if reference is not None and max(values) <= reference:
            hi = max(hi, float(reference))
            if hi - reference < step * 0.51:
                hi = float(reference) if reference >= high else hi
        count = round((hi - lo) / step) + 1
        if not 3 <= count <= 7 or hi <= lo:
            continue
        waste = (hi - lo) / (high - low or 1) + abs(count - 5) * 0.04
        if best is None or waste < best[0]:
            best = (waste, lo, hi, step)
    if best is None:
        step = base or 1
        best = (0, low, low + 4 * step, step)
    _w, low, high, step = best
    ticks, tick = [], low
    while tick < high - step * 0.01 and len(ticks) < 8:
        ticks.append(round(tick, 6))
        tick += step
    ticks.append(round(high, 6))
    return low, high, ticks


def _path(points):
    """Honest straight segments between the measured days; a missing
    day breaks the line instead of inventing a value."""
    parts, run = [], []
    for point in points + [None]:
        if point is None:
            if len(run) > 1:
                parts.append(" ".join(
                    "%s%.1f,%.1f" % ("M" if i == 0 else "L", x, y)
                    for i, (x, y) in enumerate(run)))
            run = []
        else:
            run.append(point)
    return " ".join(parts)


def _dash(style):
    if not style.get("dash"):
        return ""
    # the caller's dash is in pixels; the viewBox is 1000 wide
    nums = [float(n) * 1.3 for n in str(style["dash"]).split()
            if n.replace(".", "", 1).isdigit()]
    return ' stroke-dasharray="%s"' % " ".join("%g" % n for n in nums) \
        if nums else ""


def _legend(series):
    """Legend entries are checkboxes: unchecking one hides its line,
    its points and its tooltip rows (CSS :has, no script)."""
    out = []
    for i, (name, dot, _pts, style) in enumerate(series):
        note = ('<b>%s</b>' % esc(style["note"])) if style.get("note") \
            else ""
        out.append(
            '<label class="bb-leg"><input type="checkbox" '
            'class="bb-tgl bb-tgl-%d" checked aria-label="%s">'
            '<i style="background:%s"></i><span>%s</span>%s</label>'
            % (i, esc(_("Show or hide: %s") % name), colour(dot),
               esc(name), note))
    return '<div class="bb-legend">%s</div>' % "".join(out)


def multi_line_chart(series, label, unit="", reference=None, floor=None,
                     tall=False, ceiling=None, reference_label="",
                     small=False, ends=False, ticks=None, band=None):
    """Several measures over the same days.  series: [(name, colour,
    [(day, value), ...])] with an optional 4th item, a style dict
    {"width": 3.2, "dash": "6 4", "note": "88%", "unit": "min",
    "area": True, "notes": {day: "1 of 2"}} -- a note rides the
    tooltip figure, so a percent of two tickets says so.  `reference`
    draws a dashed line (100 % = the
    standard); `floor` starts the scale above zero."""
    series = [(item[0], item[1], dict(item[2]),
               item[3] if len(item) > 3 else {}) for item in series]
    series = [s for s in series if any(v is not None
                                       for v in s[2].values())]
    days = sorted({d for _n, _c, pts, _s in series for d in pts})
    if not days:
        return empty()
    values = [v for _n, _c, pts, _s in series for v in pts.values()
              if v is not None]
    if ticks:
        ticks = [float(t) for t in ticks]
        low, high = ticks[0], ticks[-1]
    else:
        low, high, ticks = _scale(values, floor, reference, ceiling)
    n = len(days)

    def x(i):
        return 0.5 if n == 1 else i / (n - 1.0)

    def y(v):
        # a breath of room above and below, so a peak is never clipped
        return 0.045 + 0.91 * (1.0 - (max(low, min(high, v)) - low)
                               / (high - low))

    grid = "".join(
        '<div class="bb-grid%s" style="top:%.2f%%"><span>%s</span></div>'
        % (" bb-grid-0" if tick == ticks[0] else "", 100 * y(tick),
           esc(fmt(tick) + ("%" if unit == "%" and tick == ticks[-1]
                            else ""))) for tick in ticks)
    ref = ""
    if reference is not None and low <= reference <= high:
        ref = ('<div class="bb-ref" style="top:%.2f%%"><span>%s</span>'
               '</div>' % (100 * y(reference),
                           esc(reference_label or
                               _with_unit(reference, unit))))
    # the green zone where a good day lands, and the weekends shaded,
    # so a day out of the norm shows at a glance (owner, 13.12)
    shade = ""
    if band and low <= band[1] and band[0] <= high:
        top, bottom = y(min(high, band[1])), y(max(low, band[0]))
        shade += ('<div class="bb-band" style="top:%.2f%%;height:%.2f%%">'
                  '<span>%s</span></div>' % (100 * top, 100 * (bottom - top),
                                             esc(_("norm"))))
    if 7 <= n <= 62 and all(_DAY.match(str(d)) and len(str(d)) == 10
                            for d in days):
        from datetime import date as _date
        for j, day in enumerate(days):
            if _date.fromisoformat(day).weekday() >= 5:
                left = 0.0 if j == 0 else (x(j - 1) + x(j)) / 2
                right = 1.0 if j == n - 1 else (x(j) + x(j + 1)) / 2
                shade += ('<div class="bb-wkd" style="left:%.2f%%;width:'
                          '%.2f%%"></div>' % (100 * left,
                                              100 * (right - left)))
    uid = next(_UID)
    svg, dots = [], []
    for i, (name, dot, pts, style) in enumerate(series):
        coords = [(1000 * x(j), 1000 * y(pts[d])) if pts.get(d) is not None
                  else None for j, d in enumerate(days)]
        if style.get("area") and _path(coords):
            first = next(c for c in coords if c)
            last = [c for c in coords if c][-1]
            svg.append(
                '<defs><linearGradient id="bb-g%d-%d" x1="0" y1="0" '
                'x2="0" y2="1"><stop offset="0" stop-color="%s" '
                'stop-opacity=".20"/><stop offset="1" stop-color="%s" '
                'stop-opacity=".02"/></linearGradient></defs>'
                '<path class="bb-s-%d" d="%s L%.1f,955 L%.1f,955 Z" '
                'fill="url(#bb-g%d-%d)" stroke="none"/>'
                % (uid, i, colour(dot), colour(dot), i, _path(coords),
                   last[0], first[0], uid, i))
        if _path(coords):
            svg.append(
                '<path class="bb-s-%d" d="%s" fill="none" stroke="%s" '
                'stroke-width="%s"%s stroke-linejoin="round" '
                'stroke-linecap="round" vector-effect="non-scaling-stroke"/>'
                % (i, _path(coords), colour(dot),
                   style.get("width", 2.2), _dash(style)))
        # points only where they do not make noise: a short period, or
        # the last measured day of a chart with few series
        shown = [j for j, d in enumerate(days) if pts.get(d) is not None]
        if n > 16:
            shown = shown[-1:] if len(series) <= 3 else []
        dots.extend(
            '<span class="bb-pt bb-s-%d" style="left:%.2f%%;top:%.2f%%;'
            'background:%s"></span>'
            % (i, 100 * x(j), 100 * y(pts[days[j]]), colour(dot))
            for j in shown)
    columns = []
    for j, day in enumerate(days):
        left = 0.0 if j == 0 else (x(j - 1) + x(j)) / 2
        right = 1.0 if j == n - 1 else (x(j) + x(j + 1)) / 2
        rows, marks, said = [], [], []
        for i, (name, dot, pts, style) in enumerate(series):
            if pts.get(day) is None:
                continue
            value = _with_unit(pts[day], style.get("unit", unit))
            note = (style.get("notes") or {}).get(day)
            if note:
                value = "%s · %s" % (value, note)
            rows.append((dot, name, value, "bb-s-%d" % i))
            said.append("%s %s" % (name, value))
            marks.append(
                '<span class="bb-mark bb-s-%d" style="top:%.2f%%;'
                'border-color:%s"></span>' % (i, 100 * y(pts[day]),
                                              colour(dot)))
        columns.append(
            '<div class="bb-col" tabindex="0" style="left:%.3f%%;'
            'width:%.3f%%;--f:%.4f;--cl:%.4f;--cx:%.2f%%;--to:%dpx" '
            'aria-label="%s"><span class="bb-guide"></span>%s%s</div>'
            % (100 * left, 100 * (right - left), x(j), left,
               100 * (x(j) - left) / (right - left) if right > left else 50,
               14 if x(j) <= 0.55 else -246,
               esc("%s: %s" % (day_long(day), ", ".join(said))),
               "".join(marks), tooltip(day_long(day), rows)))
    step = max(1, math.ceil((n - 1) / 5.0))
    shown = [0] if ends and n > 1 else list(range(0, n, step))
    if shown[-1] != n - 1:
        shown = shown[:-1] + [n - 1] if n - 1 - shown[-1] < step * 0.85 \
            else shown + [n - 1]
    axis = "".join(
        '<span class="%s" style="left:%.2f%%">%s</span>'
        % ("bb-x0" if j == 0 else "bb-xn" if j == n - 1 else "",
           100 * x(j), esc(day_short(days[j]))) for j in shown)
    legend = _legend(series) if len(series) > 1 else ""
    return (
        '<div class="bb-chart%s" role="group" aria-label="%s">'
        '<div class="bb-plot">%s%s<svg viewBox="0 0 1000 1000" '
        'preserveAspectRatio="none" aria-hidden="true">%s</svg>%s%s</div>'
        '<div class="bb-xaxis">%s</div>%s</div>'
        % ((" bb-tall" if tall else "") +
           (" bb-small" if small else ""), esc(label), shade + grid, ref,
           "".join(svg), "".join(dots), "".join(columns), axis, legend))


def line_chart(points, label, unit="", dot=BLUE, tall=False, band=None):
    """One measure over days, with a soft fill under the line.  A single
    day is a single honest point with its tooltip, not an apology."""
    points = [(d, v) for d, v in points if v is not None]
    if not points:
        return empty()
    return multi_line_chart([(label, dot, points, {"area": True})],
                            label, unit=unit, tall=tall, band=band)


# ------------------------------------------ sparklines and score tiles

def sparkline(points, label, notes=None, unit="%", low=0.0, high=100.0,
              dot="#5b7fb8"):
    """The dynamics of one part in a tile: a thin honest line on a
    fixed scale (0-100 for a percent, the same for every tile, so a
    flat line at the top and a jumping one are the truth and not two
    zooms), the last measured day dotted, a missing day a break.
    points: [(day, value or None), ...] for the whole period;
    `notes` is {day: "1 of 3 tickets"}, what a day's percent is of,
    said in its tooltip.  The day columns answer hover and tap but
    stay out of the keyboard's way -- the tile itself is the tab
    stop, and it says the period's figure in words."""
    points = list(points)
    notes = notes or {}
    measured = [(j, d, v) for j, (d, v) in enumerate(points)
                if v is not None]
    if not measured:
        return '<div class="bb-spark bb-spark-0" aria-hidden="true"></div>'
    n = len(points)

    def x(j):
        return 0.5 if n == 1 else j / (n - 1.0)

    def y(v):
        return 0.07 + 0.86 * (1.0 - (max(low, min(high, v)) - low)
                              / (high - low or 1))
    coords = [(1000 * x(j), 1000 * y(v)) if v is not None else None
              for j, (_d, v) in enumerate(points)]
    svg = ""
    if _path(coords):
        svg = ('<svg viewBox="0 0 1000 1000" preserveAspectRatio="none" '
               'aria-hidden="true"><path d="%s" fill="none" stroke="%s" '
               'stroke-width="1.8" stroke-linejoin="round" '
               'stroke-linecap="round" '
               'vector-effect="non-scaling-stroke"/></svg>'
               % (_path(coords), colour(dot)))
    # the last measured day, and any day standing alone between
    # gaps -- a lone point has no segment to be seen by
    dotted = {measured[-1][0]} | {
        j for j, _d, _v in measured
        if (j == 0 or points[j - 1][1] is None)
        and (j == n - 1 or points[j + 1][1] is None)}
    last = "".join(
        '<span class="bb-pt" style="left:%.2f%%;top:%.2f%%;'
        'background:%s"></span>' % (100 * x(j), 100 * y(points[j][1]),
                                    colour(dot)) for j in sorted(dotted))
    columns = []
    for j, day, value in measured:
        left = 0.0 if j == 0 else (x(j - 1) + x(j)) / 2
        right = 1.0 if j == n - 1 else (x(j) + x(j + 1)) / 2
        columns.append(
            '<span class="bb-scol" tabindex="-1" style="left:%.3f%%;'
            'width:%.3f%%;--f:%.4f;--cl:%.4f;--cx:%.2f%%" '
            'aria-label="%s"><span class="bb-guide"></span>'
            '<span class="bb-mark" style="top:%.2f%%;border-color:%s">'
            '</span>%s</span>'
            % (100 * left, 100 * (right - left), x(j), left,
               100 * (x(j) - left) / (right - left) if right > left
               else 50,
               esc("%s: %s %s" % (day_long(day), label,
                                  _with_unit(value, unit))),
               100 * y(value), colour(dot),
               tooltip(day_long(day),
                       [(dot, label, _with_unit(value, unit))],
                       notes.get(day, ""))))
    return ('<div class="bb-spark">%s%s%s</div>'
            % (svg, last, "".join(columns)))


def score_tiles(items):
    """The parts of a score, one tile each, scannable in five seconds
    (owner, 10.12 late: the parts laid over one another are "not the
    clearest and hard to read" -- so they are never laid over one
    another).  items: dicts with name, value (a percent or None),
    tone ("good" / "warn" / "bad" / "none", the state colour of the
    figure and its bar), context (what the percent is of, in words),
    points and notes for the sparkline, and a key.  The caller sorts
    -- weakest first on the overview -- and every sparkline keeps
    the same 0-100 scale, so a part made of a few tickets a day
    jumps in its own tile and breaks nobody else's scale."""
    tiles = []
    for item in items:
        value = item.get("value")
        tone = item.get("tone") or "none"
        width = 0.0 if value is None else max(0.0, min(100.0, value))
        said = ("%s: %s" % (item["name"], _with_unit(value, "%"))
                if value is not None else
                "%s: %s" % (item["name"], _("no data yet")))
        if item.get("context"):
            said += " · " + item["context"]
        tiles.append(
            '<div class="bb-tile bb-t-%s" data-part="%s" tabindex="0" '
            'aria-label="%s"><div class="bb-tile-h"><span>%s</span>'
            '<b>%s</b></div><div class="bb-tile-tr"><span '
            'style="width:%.1f%%"></span></div>%s'
            '<div class="bb-tile-n">%s</div></div>'
            % (esc(tone), esc(item.get("key", "")), esc(said),
               esc(item["name"]),
               esc(_with_unit(value, "%") if value is not None else "—"),
               width,
               sparkline(item.get("points") or [], item["name"],
                         item.get("notes")),
               esc(item.get("context", ""))))
    return '<div class="bb-tiles">%s</div>' % "".join(tiles)

# ------------------------------------------------------------------ donut

def donut(parts, centre=""):
    """A compact ring: the total in the middle, the legend beside it
    with values and shares.  Hovering, tapping or tabbing to a segment
    or its legend row lights both and shows the tooltip."""
    parts = [(name, value or 0, dot) for name, value, dot in parts]
    total = sum(v for _n, v, _c in parts)
    if not total:
        return empty()
    r, circle = 52, 2 * math.pi * 52
    live = [p for p in parts if p[1]]
    offset, arcs, rows, tips = 0.0, [], [], []
    for i, (name, value, dot) in enumerate(parts):
        share = value / total
        if value:
            gap = 3.0 if len(live) > 1 else 0.0
            arcs.append(
                '<circle class="bb-seg bb-seg-%d" r="%d" cx="66" cy="66" '
                'fill="none" stroke="%s" stroke-width="16" '
                'stroke-dasharray="%.2f %.2f" stroke-dashoffset="%.2f" '
                'tabindex="0" aria-label="%s"><title>%s</title></circle>'
                % (i, r, colour(dot), max(1.0, share * circle - gap),
                   circle, -offset * circle,
                   esc("%s: %s (%s%%)" % (name, fmt(value),
                                          fmt(round(100 * share)))),
                   esc("%s: %s" % (name, fmt(value)))))
            offset += share
        rows.append(
            '<div class="bb-drow bb-drow-%d" tabindex="0"><i '
            'style="background:%s"></i><span class="bb-drow-nm">%s</span>'
            '<b>%s</b><span class="bb-drow-pc">%s%%</span></div>'
            % (i, colour(dot), esc(name), esc(fmt(value)),
               esc(fmt(round(100 * share)))))
        tips.append('<span class="bb-dtip bb-dtip-%d">%s</span>' % (
            i, tooltip(name, [(dot, _("Share"),
                               "%s%%" % fmt(round(100 * share, 1)))],
                       _("%s of %s") % (fmt(value), fmt(total)))))
    return (
        '<div class="bb-donut"><div class="bb-donut-fig">'
        '<svg width="132" height="132" viewBox="0 0 132 132" '
        'style="transform:rotate(-90deg)">%s</svg>'
        '<div class="bb-donut-c"><b>%s</b><span>%s</span></div>%s</div>'
        '<div class="bb-donut-rows">%s</div></div>'
        % ("".join(arcs), esc(fmt(total)), esc(centre or _("total")),
           "".join(tips), "".join(rows)))


# -------------------------------------------------------------- shift bar

def day_bar(segments, total):
    """One worked day as one slim bar.  segments: (label, minutes,
    colour, detail) in order; every piece answers hover and tap with
    what it was and how long it took.  The day in words stays beside
    the bar, so the pieces are not in the keyboard's way."""
    if not total:
        return '<div class="bb-daybar bb-daybar-0"></div>'
    out, left = [], 0.0
    for label, minutes, dot, detail in segments:
        if not minutes:
            continue
        frac = minutes / float(total)
        out.append(
            '<span class="bb-segbar" tabindex="-1" style="width:%.2f%%;'
            'background:%s;--f:%.4f;--cl:%.4f" aria-label="%s">%s</span>'
            % (100 * frac, colour(dot, "#c3cedf"), left + frac / 2, left,
               esc("%s · %s" % (label, detail)),
               tooltip(label, [(dot, _("Duration"), detail)],
                       _("%s%% of the shift") % fmt(round(100 * frac)))))
        left += frac
    return '<div class="bb-daybar">%s</div>' % "".join(out)


# -------------------------------------------------------------- KPI strip

def kpi_strip(items, html=False):
    """The small KPI strip on top of a dashboard: label, figure, one
    quiet note.  items: (label, value, note); with html=True the value
    and the note are already-built markup (a coloured figure, a delta
    arrow).  The count rides along so the CSS can lay 4, 6, 8 or 12
    figures out in even rows at every width."""
    items = list(items)
    cells = []
    for label, value, note in items:
        cells.append(
            '<div class="bb-kpi"%s><div class="bb-kpi-l">%s</div>'
            '<div class="bb-kpi-v">%s</div>'
            '<div class="bb-kpi-n">%s</div></div>'
            % (helptips.attr(helptips.tip(label)), esc(label),
               value if html else esc(value),
               note if html else esc(note)))
    return ('<div class="bb-kpis" data-n="%d">%s</div>'
            % (len(items), "".join(cells)))


def swatches(items):
    """A quiet colour key: (colour, words) pairs, no interaction --
    for the shift bars, whose pieces explain themselves on hover."""
    return '<div class="bb-swatches">%s</div>' % "".join(
        '<span><i style="background:%s"></i>%s</span>'
        % (colour(dot, "#c3cedf"), esc(name)) for dot, name in items)


# ------------------------------------------------------------ folding card

def fold_card(title, sub, meta, inner):
    """A whole card that folds away, closed by default (owner, 11.12):
    the header -- the title, the card's own note and one quiet line
    saying what is inside -- is a native <summary>, so a mouse, a tap
    and the keyboard all open and close it and no script runs (the
    panel CSP forbids script anyway).  The chevron turns while the
    card is open; the body keeps whatever the card always showed."""
    head = ('<div class="bb-fold-t"><h3>%s</h3>%s</div>'
            % (esc(title),
               '<div class="sub">%s</div>' % esc(sub) if sub else ""))
    return ('<div class="card card-pad mt"><details class="bb-fold">'
            '<summary>%s<span class="bb-fold-m">%s</span>'
            '<span class="bb-fold-c" aria-hidden="true">›</span>'
            '</summary><div class="bb-fold-b">%s</div>'
            '</details></div>' % (head, esc(meta), inner))
