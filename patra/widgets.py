"""patra's own widgets: the rows (a container, a stack's header, its
stopped members as one line, folded stacks as pills two to a line), the
strip of four tiles and the live card on the right. Each is built once
and then updated in place (update()): a label is set only when its text
changed, a drawing redrawn only when its values did, so a refresh moves
nothing on screen but the figures. Colours come from the theme through
CSS classes (t-green...), never written here."""
import math

import cairo
from gi.repository import Gtk, Pango
from vyom import ui

from . import model

MONO = "JetBrainsMono Nerd Font"
CHEVRON = "\U000f0142"
STOP = "\U000f04db"
COLORS = ("red", "green", "yellow", "gray", "peach", "blue")


def set_text(label, text, markup=False):
    """A label's text, only when it changed (an unchanged one isn't laid out or drawn again)."""
    if getattr(label, "_patra_text", None) != (text, markup):
        label._patra_text = (text, markup)
        if markup:
            label.set_markup(text)
        else:
            label.set_label(text)


def recolor(widget, prefix, color, colors=COLORS):
    if getattr(widget, "_patra_color", None) == (prefix, color):
        return
    widget._patra_color = (prefix, color)
    for c in colors:
        if c != color:
            widget.remove_css_class(f"{prefix}{c}")
    if color:
        widget.add_css_class(f"{prefix}{color}")


def lbl(text, *classes, **kw):
    w = Gtk.Label(label=text, **kw)
    for c in classes:
        if c:
            w.add_css_class(c)
    return w


def box(*children, spacing=0, vertical=False, cls=None, **kw):
    b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL,
                spacing=spacing, **kw)
    if cls:
        for c in cls.split():
            b.add_css_class(c)
    for c in children:
        if c is not None:
            b.append(c)
    return b


def tile(icon, color, cls="patra-tile"):
    t = lbl(icon, cls, f"c-{color}", halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
    t._patra_color = ("c-", color)
    return t


def _rgba(widget):
    c = widget.get_color()
    return c.red, c.green, c.blue


def _round_rect(cr, x, y, w, h, r):
    r = max(0.0, min(r, w / 2, h / 2))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


# ------------------------------------------------------------------ drawings
class Line(Gtk.DrawingArea):
    """A line of the last readings over a faint fill, a dot at now, in its
    CSS colour. None in the values is a gap (the panel was closed then):
    the line breaks there."""

    def __init__(self, w=68, h=20, color="green", fill=0.08, width=1.4, n=30, hexpand=False):
        super().__init__(content_width=w, content_height=h, valign=Gtk.Align.CENTER, hexpand=hexpand)
        self.add_css_class("drawn")
        recolor(self, "t-", color)
        self.values, self.top, self.n = [], None, n
        self.fill, self.width = fill, width
        self.set_draw_func(self.draw)

    def set(self, values, top=None, color=None):
        values = list(values)[-self.n:]
        if color and getattr(self, "_patra_color", None) != ("t-", color):
            recolor(self, "t-", color)
            self.queue_draw()
        if values != self.values or top != self.top:
            self.values, self.top = values, top
            self.queue_draw()

    def draw(self, _a, cr, w, h):
        vals = self.values
        real = [v for v in vals if v is not None]
        if len(real) < 2:
            return
        r, g, b = _rgba(self)
        top = self.top or max(max(real) * 1.3, 0.5)
        n = max(len(vals), 2)
        dx = (w - 3) / (self.n - 1 if self.n > 1 else 1)
        x0 = w - 3 - dx * (n - 1)
        pad_t, pad_b = 2.5, 1.0

        def y(v):
            return h - pad_b - min(1.0, max(0.0, v / top)) * (h - pad_t - pad_b)
        runs, cur = [], []
        for i, v in enumerate(vals):
            if v is None:
                if cur:
                    runs.append(cur)
                cur = []
            else:
                cur.append((x0 + i * dx, y(v)))
        if cur:
            runs.append(cur)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        for pts in runs:
            if len(pts) < 2:
                continue
            if self.fill:
                cr.move_to(pts[0][0], h)
                for p in pts:
                    cr.line_to(*p)
                cr.line_to(pts[-1][0], h)
                cr.close_path()
                cr.set_source_rgba(r, g, b, self.fill)
                cr.fill()
            cr.move_to(*pts[0])
            for p in pts[1:]:
                cr.line_to(*p)
            cr.set_source_rgba(r, g, b, 1)
            cr.set_line_width(self.width)
            cr.stroke()
        if runs and vals[-1] is not None:
            px, py = runs[-1][-1]
            cr.arc(px, py, 2.4 if h < 30 else 3, 0, 2 * math.pi)
            cr.set_source_rgba(r, g, b, 1)
            cr.fill()
        # where the panel was closed: a faint dashed mark
        for i, v in enumerate(vals):
            if v is None and 0 < i < len(vals) - 1:
                x = round(x0 + i * dx) + 0.5
                cr.set_source_rgba(r, g, b, 0.28)
                cr.set_dash([2, 3], 0)
                cr.set_line_width(1)
                cr.move_to(x, 2)
                cr.line_to(x, h)
                cr.stroke()
                cr.set_dash([], 0)


class Bar(Gtk.DrawingArea):
    """Memory against its limit: a thin rounded bar, grey, yellow past 65 %, red past 85 %."""

    def __init__(self, w=42, h=6):
        super().__init__(content_width=w, content_height=h, valign=Gtk.Align.CENTER)
        self.add_css_class("drawn")
        self.frac = 0.0
        recolor(self, "patra-bar-", "gray")
        self.set_draw_func(self.draw)

    def set(self, frac, color=None):
        frac = max(0.0, min(1.0, frac or 0.0))
        color = color or ("red" if frac > 0.85 else "yellow" if frac > 0.65 else "gray")
        recolor(self, "patra-bar-", color)
        if abs(frac - self.frac) > 0.004 or getattr(self, "_c", None) != color:
            self.frac, self._c = frac, color
            self.queue_draw()

    def draw(self, _a, cr, w, h):
        cr.set_source_rgba(1, 1, 1, 0.08)
        _round_rect(cr, 0, 0, w, h, h / 2)
        cr.fill()
        if self.frac > 0:
            r, g, b = _rgba(self)
            cr.set_source_rgba(r, g, b, 1)
            _round_rect(cr, 0, 0, max(h, w * self.frac), h, h / 2)
            cr.fill()


class Dots(Gtk.Box):
    """One dot per container, coloured by its state."""

    def __init__(self):
        super().__init__(spacing=4, valign=Gtk.Align.CENTER)
        self.add_css_class("patra-dots")
        self.colors = []

    def set(self, colors):
        if colors == self.colors:
            return
        kids = []
        c = self.get_first_child()
        while c is not None:
            kids.append(c)
            c = c.get_next_sibling()
        while len(kids) > len(colors):
            self.remove(kids.pop())
        while len(kids) < len(colors):
            d = Gtk.Box(valign=Gtk.Align.CENTER)
            d.add_css_class("patra-dot")
            self.append(d)
            kids.append(d)
        for d, col in zip(kids, colors):
            recolor(d, "d-", col)
        self.colors = list(colors)


def keycap(keys):
    return lbl(keys, "patra-cap", valign=Gtk.Align.CENTER)


# ------------------------------------------------------------------ rows
class ContainerRow:
    """A container: its state as a round tile, its name (and stack, among
    the problems), why it needs you or its uptime; at the right its first
    port, a CPU line and figure, memory against its limit; or for a
    problem, the exit code or restarts as a chip."""

    def __init__(self, state, tag):
        _word, color, icon = model.STATES[state]
        self.state = state
        self.tile = tile(icon, color)
        self.name = lbl("", "patra-name", xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.tag = lbl("", "patra-tag", valign=Gtk.Align.CENTER) if tag else None
        self.sub = lbl("", "patra-sub", xalign=0, ellipsize=Pango.EllipsizeMode.END)
        head = box(self.name, self.tag, spacing=7)
        text = box(head, self.sub, vertical=True, valign=Gtk.Align.CENTER, hexpand=True)
        self.right = box(spacing=11, valign=Gtk.Align.CENTER)
        self.chip = self.port = self.spark = self.cpu = self.bar = self.mem = None
        if state in ("failed", "restarting"):
            self.chip = lbl("", "patra-chip", valign=Gtk.Align.CENTER)
            self.right.append(self.chip)
        elif state != "stopped":
            self.port = lbl("", "patra-port", valign=Gtk.Align.CENTER)
            self.spark = Line(68, 20, "green")
            self.cpu = lbl("…", "patra-val", xalign=1)
            self.cpu.set_size_request(46, -1)
            self.bar = Bar(42, 6)
            self.mem = lbl("…", "patra-val", xalign=1)
            self.mem.set_size_request(46, -1)
            self.right.append(self.port)
            self.right.append(box(self.spark, self.cpu, spacing=7, valign=Gtk.Align.CENTER))
            self.right.append(box(self.bar, self.mem, spacing=7, valign=Gtk.Align.CENTER))
        self.root = box(self.tile, text, self.right, spacing=12, cls="patra-row")
        if state == "stopped":
            self.root.add_css_class("dim")
        self.root._patra = self

    def update(self, info, hist, hot, sub_markup):
        c = info.c
        set_text(self.name, info.name)
        if self.tag is not None:
            set_text(self.tag, info.stack or "no stack")
        set_text(self.sub, sub_markup, markup=True)
        if self.chip is not None:
            ch = model.chip(c, info.state, info.facts, info.restarts) or ("", "gray")
            set_text(self.chip, ch[0])
            recolor(self.chip, "c-", ch[1])
        if self.port is not None:
            p = model.first_port(c)
            set_text(self.port, model.port_text(p) if p else "")
            self.port.set_visible(p is not None)
            color = "peach" if hot else "red" if info.state == "unhealthy" else "green"
            self.spark.set([h[1] for h in hist] if hist else [], None, color)
            set_text(self.cpu, model.fmt_cpu(info.cpu) if info.cpu is not None else
                     (model.fmt_cpu(hist[-1][1]) if hist and hist[-1][1] is not None else "…"))
            recolor(self.cpu, "t-", "peach" if hot else "")
            set_text(self.mem, model.fmt_mem(info.mem))
            self.bar.set((info.mem or 0) / info.limit if info.limit else 0)


class StackHeader:
    """An opened stack: its name, a dot per container, "2 of 4 OK", its CPU and memory."""

    def __init__(self):
        self.name = lbl("", "patra-stack-name", xalign=0)
        self.dots = Dots()
        self.ok = lbl("", "patra-ok")
        self.note = lbl("", "patra-sec-note", "patra-num", hexpand=True, xalign=1)
        self.root = box(self.name, self.dots, self.ok, self.note, spacing=9, cls="patra-sec")
        self.root._patra = self

    def update(self, name, items):
        dots, _ok, _color, cpu, mem = model.stack_summary(items)
        bad = sum(1 for i in items if i.trouble)
        set_text(self.name, name or "no stack")
        self.dots.set(dots)
        if all(i.state == "stopped" for i in items):
            set_text(self.ok, f"{len(items)} stopped")
            recolor(self.ok, "t-", "gray")
            set_text(self.note, "")
            return
        set_text(self.ok, f"{len(items) - bad} of {len(items)} OK")
        recolor(self.ok, "t-", "red" if bad else "green")
        set_text(self.note, f"{model.fmt_cpu(cpu)} · {model.fmt_mem(mem)}")


class Heading:
    """A heading over a group of rows: "Needs you 3 … worst first · ]t", "Folded 2 … za opens"."""

    def __init__(self, title, color, note, cap, cap_first=False):
        self.title = lbl(title, "patra-sec-title", xalign=0)
        if color:
            self.title.add_css_class(f"t-{color}")
        self.count = lbl("", "patra-sec-count")
        tail = box(spacing=7, hexpand=True, halign=Gtk.Align.END)
        bits = [keycap(cap), lbl(note, "patra-sec-note")] if cap_first else [lbl(note, "patra-sec-note"), keycap(cap)]
        for b in bits:
            tail.append(b)
        self.root = box(self.title, self.count, tail, spacing=8, cls="patra-sec")
        self.root._patra = self

    def update(self, count):
        set_text(self.count, str(count))


class StoppedLine:
    """An opened stack's stopped members, as one quiet line ("2 stopped · a, b")."""

    def __init__(self):
        self.text = lbl("", "patra-sub", xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END)
        self.root = box(tile(STOP, "gray", "patra-tile-small"), self.text, spacing=12, cls="patra-stopped")
        self.root.add_css_class("dim")
        self.root._patra = self

    def update(self, names):
        from gi.repository import GLib
        set_text(self.text, f"<b>{len(names)} stopped</b> · " + GLib.markup_escape_text(", ".join(names)), markup=True)


class Pill:
    """A folded stack: its name, dots, how many are OK, its CPU and memory."""

    def __init__(self, on_click):
        self.stack = None
        self.name = lbl("", "patra-pill-name", xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.name.set_max_width_chars(12)
        self.dots = Dots()
        self.count = lbl("", "patra-pill-count", xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.cpu = lbl("", "patra-val", xalign=1)
        self.mem = lbl("", "patra-val", xalign=1)
        self.mem.set_size_request(46, -1)
        vals = box(self.cpu, self.mem, spacing=10, hexpand=True, halign=Gtk.Align.END)
        self.root = box(lbl(CHEVRON, "patra-chevron"), self.name, self.dots, self.count, vals, spacing=10,
                        cls="patra-pill", hexpand=True)
        click = Gtk.GestureClick()
        click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        click.connect("pressed", lambda *_: on_click(self))
        self.root.add_controller(click)

    def update(self, name, items):
        self.stack = name
        dots, ok, color, cpu, mem = model.stack_summary(items)
        stopped = all(i.state == "stopped" for i in items)
        set_text(self.name, name or "no stack")
        self.dots.set(dots)
        set_text(self.count, ok)
        recolor(self.count, "t-", color)
        (self.root.add_css_class if stopped else self.root.remove_css_class)("dim")
        quiet = not any(i.up for i in items)       # nothing runs: no figures
        set_text(self.cpu, "" if quiet else model.fmt_cpu(cpu))
        set_text(self.mem, "" if quiet else model.fmt_mem(mem))


class PillLine:
    """Two folded stacks side by side (one row of the list: patra keeps
    which of the two is selected)."""

    def __init__(self, n, on_click):
        self.pills = [Pill(on_click) for _ in range(n)]
        self.root = box(spacing=8, homogeneous=True, cls="patra-pills")
        for p in self.pills:
            p.line = self
            self.root.append(p.root)
        if n == 1:
            self.root.append(Gtk.Box())
        self.root._patra = self
        # the list row around it doesn't light up itself: the selected pill does
        self.root.connect("notify::parent", self._parented)

    @staticmethod
    def _parented(w, _p):
        par = w.get_parent()
        if par is not None:
            par.add_css_class("patra-pillrow")

    def update(self, stacks, groups):
        for p, s in zip(self.pills, stacks):
            p.update(s, groups.get(s, []))

    def set_col(self, col):
        for i, p in enumerate(self.pills):
            (p.root.add_css_class if i == col else p.root.remove_css_class)("sel")


# ------------------------------------------------------------------ the strip
class Strip:
    """Four tiles over the list: how many need you (and in which stacks),
    how many run (in how many stacks), how many are stopped, and the total
    CPU (a line) and memory against the host's."""

    def __init__(self):
        self.need_n = lbl("0", "patra-big", valign=Gtk.Align.BASELINE)
        self.need_w = lbl("need you", "patra-tile-word", "patra-need-word", valign=Gtk.Align.BASELINE)
        self.need_sub = lbl("", "patra-tile-sub", xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.need = box(box(self.need_n, self.need_w, spacing=8), self.need_sub, vertical=True, spacing=1,
                        cls="patra-fig patra-fig-need")
        self.run_n, self.run_sub, self.run = self.fig("running", "green")
        self.stop_n, self.stop_sub, self.stop = self.fig("stopped", "gray")
        self.cpu_line = Line(77, 18, "white", fill=0.0, width=1.4, n=40)
        self.cpu_v = lbl("", "patra-val", hexpand=True, xalign=1)
        self.mem_bar = Bar(77, 6)
        self.mem_v = lbl("", "patra-val", hexpand=True, xalign=1)
        cpu = box(lbl("CPU", "patra-lbl", xalign=0, width_chars=4), self.cpu_line, self.cpu_v, spacing=9)
        mem = box(lbl("MEM", "patra-lbl", xalign=0, width_chars=4), self.mem_bar, self.mem_v, spacing=9)
        inner = box(cpu, mem, vertical=True, spacing=7, hexpand=True, valign=Gtk.Align.CENTER)
        self.total = box(inner, hexpand=True, cls="patra-fig patra-fig-total")   # a row: the pair sits in the middle
        self.root = box(self.need, self.run, self.stop, self.total, spacing=10, cls="patra-strip")

    @staticmethod
    def fig(word, color):
        n = lbl("0", "patra-big", f"t-{color}", valign=Gtk.Align.BASELINE)
        w = lbl(word, "patra-tile-word", f"t-{color}", valign=Gtk.Align.BASELINE)
        sub = lbl("", "patra-tile-sub", xalign=0, ellipsize=Pango.EllipsizeMode.END)
        return n, sub, box(box(n, w, spacing=7), sub, vertical=True, spacing=1, cls="patra-fig patra-fig-small")

    def update(self, s, total_hist, host_mem):
        need = s["need"]
        set_text(self.need_n, str(need))
        (self.need.add_css_class if need else self.need.remove_css_class)("bad")
        recolor(self.need_n, "t-", "red" if need else "green")
        recolor(self.need_w, "t-", "red" if need else "green")
        set_text(self.need_sub, f"in {s['where']}" if need else "all fine")
        set_text(self.run_n, str(s["running"]))
        set_text(self.run_sub, f"{s['stacks']} {'stack' if s['stacks'] == 1 else 'stacks'}")
        set_text(self.stop_n, str(s["stopped"]))
        set_text(self.stop_sub, s["stopped_note"])
        self.cpu_line.set(total_hist)
        set_text(self.cpu_v, f"{s['cpu']:.0f}%")
        hm = host_mem or 0
        self.mem_bar.set(s["mem"] / hm if hm else 0, "gray")
        dim = f"<span alpha='60%'>/{model.fmt_mem(hm)}</span>" if hm else ""
        set_text(self.mem_v, f"{model.fmt_mem(s['mem'])}{dim}", markup=True)


# ------------------------------------------------------------------ the live card
class Chart(Gtk.Box):
    """The live card's area chart: the last readings (one every 3 s while
    the panel is open), the time it covers under it."""

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.line = Line(300, 48, "green", fill=0.14, width=1.6, n=40, hexpand=True)
        self.empty = lbl("Sampled while the panel is open", "patra-chart-empty", ellipsize=Pango.EllipsizeMode.END)
        over = Gtk.Overlay()
        over.set_child(self.line)
        over.add_overlay(self.empty)
        self.empty.set_can_target(False)
        self.left = lbl("", "patra-chart-time", xalign=0, hexpand=True)
        self.right = lbl("now", "patra-chart-time", xalign=1)
        self.append(over)
        self.append(box(self.left, self.right))

    def set(self, hist, color, now):
        vals, prev = [], None
        for t, cpu, _m in hist:
            if prev is not None and t - prev > 40:   # closed meanwhile (a folded one is read every 12 s)
                vals.append(None)
            vals.append(cpu)
            prev = t
        real = [v for v in vals if v is not None]
        top = model.nice_ceiling(max(real) * 1.15) if real else None
        self.line.set(vals, max(top or 1, 1.0), color)
        self.empty.set_visible(len(real) < 2)
        if not hist:
            set_text(self.left, "")
        elif None in vals:
            set_text(self.left, "while open")
        else:
            set_text(self.left, f"{model.duration(now - hist[0][0])} ago")


class LiveCard:
    """The selected container, live: name, state and uptime; image ·
    stack · restarts; why it's in trouble; big CPU and memory figures (with
    its limit) and its first port; an area chart; the last log lines;
    the actions with their keys. Built per container (and again only when
    it starts or stops), then updated in place."""

    def __init__(self, plugin, info):
        self.p, self.id = plugin, info.id
        self.running = info.c.get("State") == "running"
        word, color, icon = model.STATES[info.state]
        self.name = lbl(info.name, "patra-ptitle", xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.chip_icon = lbl(icon, "patra-chip-icon")
        self.chip_word = lbl(word)
        self.chip = box(self.chip_icon, self.chip_word, spacing=4, cls="patra-chip patra-state-chip",
                        valign=Gtk.Align.CENTER)
        self.up = lbl("", "patra-pmeta", "patra-num", hexpand=True, xalign=1)
        head = box(self.name, self.chip, self.up, spacing=9)
        self.meta = lbl("", "patra-pmeta", xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.n_title = lbl("", "patra-notice-title", xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
        self.n_text = lbl("", "patra-notice-text", xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
        self.notice = box(self.n_title, self.n_text, vertical=True, spacing=1, cls="patra-notice")
        self.cpu_n = lbl("—", "patra-big", "patra-big-card", valign=Gtk.Align.BASELINE)
        self.mem_n = lbl("—", "patra-big", "patra-big-card", valign=Gtk.Align.BASELINE)
        self.mem_u = lbl("", "patra-unit", valign=Gtk.Align.BASELINE)
        self.port = lbl("", "patra-port", "patra-port-big", halign=Gtk.Align.END)
        cpu = box(lbl("CPU", "patra-lbl", xalign=0), box(self.cpu_n, lbl("%", "patra-unit", valign=Gtk.Align.BASELINE),
                                                           spacing=4), vertical=True, spacing=2)
        mem = box(lbl("MEMORY", "patra-lbl", xalign=0), box(self.mem_n, self.mem_u, spacing=4), vertical=True,
                  spacing=2)
        self.port_box = box(lbl("PORT", "patra-lbl", xalign=1), self.port, vertical=True, spacing=6,
                            hexpand=True, halign=Gtk.Align.END)
        figs = self.figs = box(cpu, mem, self.port_box, spacing=22)
        self.chart = Chart()
        card = self.figcard = box(figs, self.chart, vertical=True, spacing=6, cls="patra-soft")
        self.logs = [lbl("", "patra-log", xalign=0, ellipsize=Pango.EllipsizeMode.END) for _ in range(4)]
        self.logs_box = box(*self.logs, vertical=True, cls="patra-logs")
        self.logs_set = None
        c = info.c
        if self.running or info.c.get("State") == "restarting":     # a crash loop: restart or stop it
            btns = [("Restart", lambda: plugin.do(self.c, "restart"), "primary", "", "R"),
                    ("Logs", lambda: plugin.logs(self.c), "", "", "⏎"),
                    ("Shell", lambda: plugin.shell(self.c), "", "", "o"),
                    ("", lambda: plugin.do(self.c, "stop"), "danger", STOP, "x")]
        else:
            btns = [("Start", lambda: plugin.do(self.c, "start"), "primary", "", "x"),
                    ("Logs", lambda: plugin.logs(self.c), "", "", "⏎"),
                    ("Remove", lambda: plugin.remove(self.c), "danger", "", "dd")]
        self.btns = box(spacing=6, cls="patra-btns")
        for b in btns:
            w = ui.button(*b)
            w.add_css_class("patra-btn")
            if not b[0]:
                w.set_tooltip_text("Stop (x)")
            self.btns.append(w)
        self.c = c
        self.root = box(box(head, self.meta, vertical=True, spacing=4), self.notice, card, self.logs_box, self.btns,
                        vertical=True, spacing=11, cls="patra-card")

    def update(self, info, hist, logs_text, now, hot=False):
        p, c = self.p, info.c
        self.c = c
        word, color, icon = model.STATES[info.state]
        set_text(self.name, info.name)
        set_text(self.chip_icon, icon)
        set_text(self.chip_word, word if info.state != "failed" else f"Exited {model.exit_code(c, info.facts)}")
        recolor(self.chip, "c-", color)
        up = model.uptime(c) or model.ago(c, info.facts, now)
        set_text(self.up, up if info.state != "restarting" else "")
        f = info.facts or {}
        image = f.get("image") or c.get("Image", "")
        rs = f.get("restarts")
        bits = [f"<span font_family='{MONO}' foreground='{p.colors['sub1']}'>{_esc(image)}</span>",
                f"{_esc(info.stack)} stack" if info.stack else "no stack"]
        if rs is not None:
            bits.append(f"{rs} {'restart' if rs == 1 else 'restarts'}")
        set_text(self.meta, " · ".join(bits), markup=True)
        n = model.notice(c, info.state, info.facts, info.restarts, now)
        self.notice.set_visible(n is not None)
        if n is not None:
            set_text(self.n_title, n[0])
            set_text(self.n_text, n[1])
            recolor(self.notice, "n-", n[2])
        cpu = info.cpu if info.cpu is not None else (hist[-1][1] if hist and self.running else None)
        if cpu is not None and self.running:
            set_text(self.cpu_n, f"{cpu:.0f}" if cpu >= 10 else f"{cpu:.1f}")
        else:
            set_text(self.cpu_n, "—")
        lim = info.limit
        if info.mem is not None and self.running:
            a, unit = model.mem_parts(info.mem)
            set_text(self.mem_n, a)
            set_text(self.mem_u, f"{unit} / {model.mem_long(lim)}" if lim else unit)
        else:
            set_text(self.mem_n, "—")
            set_text(self.mem_u, f"limit {model.mem_long(lim)}" if lim else "")
        pt = model.first_port(c)
        set_text(self.port, model.port_text(pt, spaced=True) if pt else "")
        self.port_box.set_visible(pt is not None)
        ccol = "peach" if hot else "red" if info.state in ("unhealthy", "failed") else \
            "yellow" if info.state == "restarting" else "green" if self.running else "gray"
        self.chart.set(hist or [], ccol, now)
        self.figcard.set_visible(self.running or len(hist or ()) >= 2)   # a stopped one: its last minutes, if any
        self.figs.set_visible(self.running)
        if logs_text is not None and logs_text != self.logs_set:
            self.logs_set = logs_text
            lines = p.color_logs(logs_text, 4)
            for i, w in enumerate(self.logs):
                set_text(w, lines[i] if i < len(lines) else "", markup=True)
                w.set_visible(i < len(lines) or (i == 0))
            if not lines:
                set_text(self.logs[0], "(no logs)")
        elif self.logs_set is None:
            set_text(self.logs[0], "reading logs…")
            for w in self.logs[1:]:
                w.set_visible(False)


class StackCard:
    """A folded stack's card: its containers with their states, its CPU and memory."""

    def __init__(self, plugin):
        self.p = plugin
        self.name = lbl("", "patra-ptitle", xalign=0)
        self.dots = Dots()
        self.ok = lbl("", "patra-ok")
        self.cpu_n = lbl("", "patra-big", "patra-big-card", valign=Gtk.Align.BASELINE)
        self.mem_n = lbl("", "patra-big", "patra-big-card", valign=Gtk.Align.BASELINE)
        self.mem_u = lbl("", "patra-unit", valign=Gtk.Align.BASELINE)
        cpu = box(lbl("CPU", "patra-lbl", xalign=0), box(self.cpu_n, lbl("%", "patra-unit",
                                                                           valign=Gtk.Align.BASELINE), spacing=4),
                  vertical=True, spacing=2)
        mem = box(lbl("MEMORY", "patra-lbl", xalign=0), box(self.mem_n, self.mem_u, spacing=4), vertical=True,
                  spacing=2)
        self.figs = box(cpu, mem, spacing=22, cls="patra-soft")
        self.list = box(vertical=True, spacing=6)
        self.hint = box(keycap("za"), lbl("opens it in the list", "patra-pmeta"), spacing=7)
        self.root = box(box(self.name, self.dots, self.ok, spacing=9), self.figs,
                        self.list, self.hint, vertical=True, spacing=12, cls="patra-card")
        self.key = None

    def update(self, name, items, opened=False):
        dots, ok, color, cpu, mem = model.stack_summary(items)
        set_text(self.name, name or "no stack")
        self.dots.set(dots)
        set_text(self.ok, ok)
        recolor(self.ok, "t-", color)
        self.figs.set_visible(any(i.up or i.trouble for i in items))
        set_text(self.cpu_n, f"{cpu:.0f}" if cpu >= 10 else f"{cpu:.1f}")
        a, unit = model.mem_parts(mem)
        set_text(self.mem_n, a)
        set_text(self.mem_u, unit)
        key = [(i.name, i.state) for i in items]
        if key != self.key:
            self.key = key
            while (c := self.list.get_first_child()) is not None:
                self.list.remove(c)
            for i in sorted(items, key=lambda i: (model.RANK.get(i.state, 3), not i.up, i.name))[:9]:
                word, col, icon = model.STATES[i.state]
                self.list.append(box(lbl(icon, "patra-mini-icon", f"t-{col}"),
                                     lbl(i.name, "patra-mini-name", xalign=0, hexpand=True,
                                         ellipsize=Pango.EllipsizeMode.END),
                                     lbl(word, "patra-mini-state", f"t-{col}"), spacing=9))
            if len(items) > 9:
                self.list.append(lbl(f"and {len(items) - 9} more", "patra-pmeta", xalign=0))
        self.hint.set_visible(not opened)


def _esc(text):
    from gi.repository import GLib
    return GLib.markup_escape_text(text or "")
