"""patra (पात्र, "vessel"): Docker containers for Vyom.

Triage first. A strip of four tiles says the state of everything (how many
need you and in which stacks, how many run, how many are stopped, the
total CPU and memory); under it the containers that need you, worst first,
each with why ("exit 137 · out of memory (512M) · 6 min ago"); then the
stacks with trouble, opened, each with a dot per container, how many are
OK and what it costs; the healthy and stopped stacks fold into pills, two
to a line, so the problems never scroll away (za / zR / zM open and fold).
The right side is the selected container live: big CPU and memory figures,
an area chart, the last log lines, the actions.

Never wakes a stopped Docker daemon (it's often socket-activated): it says
Docker isn't running instead. Reads only while the panel shows.
"""
import collections
import json
import logging
import os
import re
import shutil
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from gi.repository import GLib, Gtk
from vyom import Hint, Row, Section, ui, util
from vyom import Plugin as Base
from vyom.keys import Bind

from . import engine, model, vim, widgets

# KEYBINDS (generated from patra/vim.py by scripts/keybinds.py; don't edit by hand)
# keybind: Vyom/docker:normal | Enter | Follow the selected container's logs in a terminal (on a folded stack: open it)
# keybind: Vyom/docker:normal | o | Open a shell in the selected container
# keybind: Vyom/docker:normal | x | Stop the selected container, or start a stopped one
# keybind: Vyom/docker:normal | R | Restart the selected container
# keybind: Vyom/docker:normal | d d | Remove the selected stopped container (y confirms)
# keybind: Vyom/docker:normal | y y | Copy the container's name
# keybind: Vyom/docker:normal | r | Reload the list now
# keybind: Vyom/docker:normal | ] t | Jump to the next container that needs you
# keybind: Vyom/docker:normal | [ t | Jump to the previous container that needs you
# keybind: Vyom/docker:normal | z a | Toggle the selected stack's fold (open a folded one, fold an open one)
# keybind: Vyom/docker:normal | z R | Open every stack (the list then scrolls)
# keybind: Vyom/docker:normal | z M | Fold every stack into pills
# keybind: Vyom/docker leader:normal | Space c r | Restart the selected container
# keybind: Vyom/docker leader:normal | Space c s | Stop the selected container, or start a stopped one
# keybind: Vyom/docker leader:normal | Space c l | Follow the selected container's logs in a terminal
# keybind: Vyom/docker leader:normal | Space c h | Open a shell in the selected container
# keybind: Vyom/docker leader:normal | Space o t | Open a shell in the selected container, in a terminal
# keybind: Vyom/docker leader:normal | Space o p | Open the selected container's port in the browser (localhost)
# keybind: Vyom/docker leader:normal | Space y y | Copy the container's name
# keybind: Vyom/docker leader:normal | Space y i | Copy the container's ID
# keybind: Vyom/docker leader:normal | Space y p | Copy the container's ports
# keybind: Vyom/docker leader:normal | Space f r | Show only running containers (again: show all)
# keybind: Vyom/docker leader:normal | Space f s | Show only stopped containers (again: show all)
# keybind: Vyom/docker leader:normal | Space f t | Show only the ones that need you (again: show all)
# keybind: Vyom/docker leader:normal | Space f c | Clear the filter: show every container
# keybind: Vyom/docker leader:normal | Space s c | Sort the containers by CPU (busiest first; again: the usual order)
# keybind: Vyom/docker leader:normal | Space s m | Sort the containers by memory (biggest first; again: the usual order)
# keybind: Vyom/docker leader:normal | Space s n | Sort the containers by name (A to Z; again: the usual order)
# keybind: Vyom/docker leader:normal | Space d d | Remove the selected stopped container (y confirms)
# END KEYBINDS

HISTORY = 40          # readings kept per container while Vyom runs (2 min at one every 3 s)
TICK = 3              # seconds between readings while the panel shows
SOON = 1              # a container read for the first time is read again this soon (CPU needs two readings)
EVENTS_EVERY = 20     # seconds between reads of the last 10 minutes' restarts
FRESH = 1.5           # seconds a reading is new enough for search() to filter it instead of asking again
CLI_LOGS_EVERY = 3    # without the socket, the preview's logs every this many readings (a `docker logs` each)
AWAY_EVERY = 4        # rows out of sight (and folded stacks): their stats every this many readings (Docker
                      # has no call for many containers' stats: each is a request)
FACTS_AGAIN = 15      # seconds before an unhealthy container's health checks are read again
FACTS_MAX = 12        # inspect calls in one reading at most (the rest come with the next)
STATES = model.STATES
TROUBLE = set(model.TROUBLE)


@dataclass
class Head(Section):
    """A heading row patra draws itself (Needs you, a stack's header, Folded)."""
    data: Any = None


def daemon_up():
    """Without starting a command: systemd over D-Bus (engine.up())."""
    try:
        return engine.up()
    except Exception:   # noqa: BLE001  (then the old way)
        pass
    if shutil.which("systemctl"):
        return util.run(["systemctl", "is-active", "--quiet", "docker.service"])[0] == 0
    return util.run(["docker", "info", "--format", "x"], timeout=3)[0] == 0


def health(c):
    """The state a container's list entry says (before the events and inspect add to it)."""
    return model.state(c)


def matches(query, text):
    """The search: every word of it in the text, in any order, any case (one
    word may also be scattered letters in order, as before)."""
    words = query.lower().split()
    if not words:
        return True
    t = text.lower()
    if all(w in t for w in words):
        return True
    return len(words) == 1 and util.fuzzy(words[0], t) is not None


def to_bytes(text):
    m = re.match(r"\s*([\d.]+)\s*([KMGT]?i?B)", text or "")
    if not m:
        return 0.0
    mult = {"B": 1, "KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12, "KiB": 1024, "MiB": 1024 ** 2,
            "GiB": 1024 ** 3, "TiB": 1024 ** 4}.get(m.group(2), 1)
    return float(m.group(1)) * mult


def pct(text):
    try:
        return float((text or "").strip().rstrip("%"))
    except ValueError:
        return 0.0


def theme_hex(name, fallback):
    """A theme colour (@red...) as #rrggbb for Pango markup (main thread)."""
    try:
        w = Gtk.Label()
        w.add_css_class(f"t-{name}")
        c = w.get_color()
        return "#%02x%02x%02x" % (round(c.red * 255), round(c.green * 255), round(c.blue * 255))
    except (AttributeError, TypeError):
        return fallback


# ------------------------------------------------------------------ reading (worker threads, no widgets)
def cli_ps():
    code, out = util.run(["docker", "ps", "-a", "--format", "{{json .}}"], timeout=8)
    conts = []
    for line in out.splitlines() if code == 0 else []:
        try:
            conts.append(json.loads(line))
        except ValueError:
            continue
    return conts


def cli_stats():
    """`docker stats --no-stream` (a second or two) as {id12: {cpu, mem, limit}}."""
    code, out = util.run(["docker", "stats", "--no-stream", "--format", "{{json .}}"], timeout=10)
    st = {}
    for line in out.splitlines() if code == 0 else []:
        try:
            j = json.loads(line)
        except ValueError:
            continue
        use, _, limit = j.get("MemUsage", "").partition(" / ")
        if j.get("ID"):
            st[j["ID"][:12]] = {"cpu": pct(j.get("CPUPerc")), "mem": to_bytes(use), "limit": to_bytes(limit)}
    return st


def cli_restarts():
    code, out = util.run(["docker", "events", "--since", "10m", "--until", str(int(time.time())),
                          "--filter", "type=container", "--filter", "event=die", "--format", "{{json .}}"],
                         timeout=6)
    n = {}
    for line in out.splitlines() if code == 0 else []:
        try:
            j = json.loads(line)
        except ValueError:
            continue
        cid = (j.get("id") or j.get("Actor", {}).get("ID") or "")[:12]
        if cid:
            n[cid] = n.get(cid, 0) + 1
    return n


def cli_inspect(ids):
    """`docker inspect` of a few containers (one command) as {id12: facts}."""
    if not ids:
        return {}
    code, out = util.run(["docker", "inspect", *ids], timeout=8)
    try:
        items = json.loads(out) if code == 0 else []
    except ValueError:
        items = []
    return {(j.get("Id") or "")[:12]: engine.facts(j) for j in items if isinstance(j, dict)}


def cli_logs(cid):
    code, out = util.run(["docker", "logs", "--timestamps", "--tail", "14", cid], timeout=6)
    return out if code == 0 else None


class Plugin(Base):
    name, title, icon, color = "patra", "Docker", "\U000f0868", "blue"
    placeholder = "Filter containers…"
    preview = True
    preview_width = 330
    # Vyom's own live refresh would run search() again and rebuild the rows
    # and the preview every time (they flickered); patra reads on its own
    # timer and changes on screen only what changed (see sync()).
    live = 0
    hints = [Hint("Enter", "logs"), Hint("R", "restart"), Hint("x", "stop/start"), Hint("o", "shell"),
             Hint("]t", "next problem"), Hint("za", "fold")]
    modal = True                # vim keys (Vyom 0.7): NORMAL first, / filters
    start_mode = "normal"
    key_groups = vim.GROUPS

    @property
    def empty_text(self):
        """The empty list's words: what was searched for, when it was a search."""
        q = self.panel.query().strip() if self.panel is not None else ""
        if q:
            return f"No container matches “{q}”"
        return f"No {self.only} containers" if self.only else "No containers"

    def __init__(self, vyom, conf):
        super().__init__(vyom, conf)
        self.stats = {}           # id12 -> {"cpu": % or None, "mem": bytes, "limit": bytes}
        self.snap = None          # the last reading: {"up", "api", "conts", "at"}
        self.api = True           # Docker's socket answers (else the docker command)
        self.engine_stats = engine.Stats()
        self.hist = {}            # id12 -> deque of (time, cpu %, memory bytes): kept while Vyom runs
        self.total = collections.deque(maxlen=HISTORY)   # (time, every container's CPU together)
        self.facts = {}           # id12 -> (key, when read, inspect's facts): only the ones that need it
        self.restarts = {}        # id12 -> deaths in the last 10 minutes
        self.events_at = 0.0
        self.host_mem = model.meminfo_total()
        self.view = None          # the last reading worked out: infos, groups, opened stacks, strip figures
        self.overrides = {}       # stack -> True opened / False folded (za, zR, zM), until the panel closes
        self.expanded = set()     # stacks whose stopped members show as rows (za on their line)
        self.pill_col = 0         # which of the two pills on a pill line is selected
        self.only = ""            # Space f: "", "running", "stopped" or "trouble"
        self.sort_by = ""         # Space s: "", "cpu", "mem" or "name"
        self.timer = 0            # the next reading's GLib timer
        self.gen = 0              # bumped on close / park: a reading that lands after it is dropped
        self.busy = False         # a reading runs
        self.again = False        # read again as soon as it lands (an action happened)
        self.reads = 0
        self.want = None          # the item (its key) to select again after the list is rebuilt
        self.want_index = 0       # where it was (a removed one's neighbour is selected instead)
        self.page_h = 0           # the list's height on screen (what fits before stacks fold)
        self.panel_h = 650        # the panel's height (read on the main loop: search() runs in a thread)
        self.cards = collections.OrderedDict()   # (ID, running) -> LiveCard (the last few)
        self.row_cache = collections.OrderedDict()   # a row's skeleton -> its widgets (reused by a rebuild)
        self.stack_card = None
        self.strip_w = None
        self.toptag = None
        self.logs_text = {}       # ID -> its last log lines (text)
        self.logs_busy = set()
        self.colors = {"red": "#ff9389", "yellow": "#f3d47f", "green": "#8ee2a6", "dim": "#6a6d74",
                       "sub0": "#b3b5ba", "sub1": "#cdcfd3"}
        self.terminal = self.conf.get("terminal") or os.environ.get("TERMINAL") or \
            next((t for t in ("kitty", "foot", "alacritty", "wezterm") if shutil.which(t)), "xterm")

    # ------------------------------------------------------------ lifecycle
    def opened(self, args):
        super().opened(args)
        try:
            self.panel_h = self.panel.sizes()[1]
        except (AttributeError, TypeError, IndexError):
            pass
        self.colors = {"red": theme_hex("red", "#ff9389"), "yellow": theme_hex("yellow", "#f3d47f"),
                       "green": theme_hex("green", "#8ee2a6"), "dim": theme_hex("gray", "#80838a"),
                       "sub0": theme_hex("sub0", "#b3b5ba"), "sub1": theme_hex("sub1", "#cdcfd3")}
        self.watch_scroll()
        self.start_ticking(0)

    def closed(self):
        self.stop_ticking()
        self.logs_text.clear()    # the cards and row widgets stay (a reopen reuses them); the readings stay
        self.overrides.clear()    # the next opening shows the triage again
        self.expanded.clear()

    def parked(self):
        """Out of sight (another workspace): no readings until it shows again."""
        self.stop_ticking()

    def unparked(self):
        self.start_ticking(0)

    def showing(self):
        p = self.panel
        return p is not None and p.get_visible() and not getattr(p, "parked", False)

    def start_ticking(self, delay):
        if self.timer:
            GLib.source_remove(self.timer)
        self.timer = GLib.timeout_add(int(delay * 1000), self.tick)

    def stop_ticking(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        self.gen += 1             # what's being read now is dropped when it lands
        self.busy = False
        self.again = False

    def kick(self):
        """After an action: the list again at once (one request, or `docker
        ps`), without waiting for the stats; then a full reading."""
        if not self.showing():
            return
        gen = self.gen
        self.background(lambda: self.read(), lambda snap: self.landed_list(gen, snap))
        if self.busy:
            self.again = True
        else:
            self.start_ticking(TICK)

    def landed_list(self, gen, snap):
        if gen != self.gen or not isinstance(snap, dict):
            return
        self.take(snap)
        self.sync()

    # ------------------------------------------------------------ reading
    def tick(self):
        """One reading in a worker thread: whether Docker runs, the list,
        the running containers' stats, why the ones in trouble are (inspect,
        cached), the preview's logs, now and then the restarts; all over one
        kept-alive connection to the socket. The next one is timed from when
        this one lands, so two never overlap."""
        self.timer = 0
        if not self.showing() or self.busy:
            return False
        self.busy = True
        self.reads += 1
        gen, logs_for, n = self.gen, self.preview_id(), self.reads
        seen = None if self.sort_by in ("cpu", "mem") or n % AWAY_EVERY == 1 else self.on_screen()

        def work():
            snap = None
            try:
                snap = self.read(stats=True, logs_for=logs_for, n=n, seen=seen)
            except Exception:   # a bug in a reading mustn't stop the next one
                logging.getLogger("vyom.patra").exception("reading failed")
            GLib.idle_add(self.landed, gen, snap, priority=GLib.PRIORITY_DEFAULT)
        threading.Thread(target=work, daemon=True).start()
        return False

    def on_screen(self):
        """The IDs of the containers in sight (and the selected one), or None
        when that can't be told: those are read every time, the others (and
        the ones folded into pills) now and then (AWAY_EVERY)."""
        p = self.panel
        try:
            adj = p.scroll.get_vadjustment()
            top, bottom = adj.get_value(), adj.get_value() + adj.get_page_size()
            seen = set()
            for r, w in p.items:
                d = r.data or {}
                if d.get("kind") != "c":
                    continue
                res = w.translate_coordinates(p.list, 0, 0)
                if not res or (len(res) == 3 and not res[0]):
                    continue
                y = res[-1]
                if y + w.get_height() >= top and y <= bottom:
                    seen.add(d.get("ID"))
            sel = self.preview_id()
            if sel:
                seen.add(sel)
            return seen
        except (AttributeError, TypeError, IndexError):
            return None

    def wanted_facts(self, conts, restarts, sel=None, now=None):
        """The containers whose inspect answer is missing or out of date: the
        ones that need you, a crash loop's, the selected one (worker thread)."""
        now = now or time.monotonic()
        out = []
        for c in conts:
            cid = c["ID"][:12]
            r = restarts.get(cid, 0)
            if not (model.needs_facts(c, r) or cid == sel):
                continue
            key = model.facts_key(c, r)
            had = self.facts.get(cid)
            stale = had is not None and "(unhealthy)" in (c.get("Status") or "") and now - had[1] > FACTS_AGAIN
            if had is None or had[0] != key or stale:
                out.append((cid, key))
        return out[:FACTS_MAX]

    def read(self, stats=False, logs_for=None, n=0, seen=None):
        """A reading (worker thread): {"up", "api", "conts", "stats", "restarts", "facts", "logs", "t0", "at"}."""
        now = time.monotonic()
        if not daemon_up():
            return {"up": False, "api": self.api, "conts": [], "t0": now, "at": now}
        with engine.Session(5) as s:
            conts = engine.containers(s)
            api = conts is not None
            if not api and engine.refused(s):
                return {"up": False, "api": self.api, "conts": [], "t0": now, "at": time.monotonic()}
            if not api:           # no access to Docker's socket: the commands
                conts = cli_ps()
            snap = {"up": True, "api": api, "conts": conts, "t0": now, "at": now}
            restarts = self.restarts
            if stats:
                running = [c["ID"][:12] for c in conts if c.get("State") == "running"]
                ids = running if seen is None else [cid for cid in running if cid in seen]
                snap["stats"] = self.engine_stats.read(ids, s, running) if api else cli_stats()
                snap["running"] = running
                snap["soon"] = api and self.engine_stats.needs_second(ids)
                if time.time() - self.events_at > EVENTS_EVERY:
                    self.events_at = time.time()
                    restarts = snap["restarts"] = (engine.restarts(model.WINDOW_MIN, s) if api else None) or \
                        ({} if api else cli_restarts())
                if logs_for and (api or n % CLI_LOGS_EVERY == 1):
                    snap["logs"] = (logs_for, engine.logs(logs_for, 6, s) if api else cli_logs(logs_for))
            want = self.wanted_facts(conts, restarts, logs_for[:12] if logs_for else None, now)
            if want:
                got = {cid: engine.inspect(cid, s) for cid, _ in want} if api else cli_inspect([c for c, _ in want])
                snap["facts"] = {cid: (key, now, got.get(cid)) for cid, key in want if got.get(cid)}
        snap["at"] = time.monotonic()    # when it was read to the end (the commands take a second or two)
        return snap

    def landed(self, gen, snap):
        if gen != self.gen:       # closed or parked meanwhile
            return False
        self.busy = False
        if snap is not None:
            self.take(snap)
            self.sync()
        if self.showing() and not self.timer:
            self.start_ticking(0 if self.again else SOON if snap and snap.get("soon") else TICK)
        self.again = False
        return False

    def take(self, snap):
        """A reading's numbers into the history (main thread). A list read
        before the one shown (a reading that started before an action) is
        older news: its stats count, its list doesn't."""
        if self.snap is None or snap["t0"] >= self.snap.get("t0", 0):
            self.snap = snap
            self.api = snap.get("api", self.api)
        if "restarts" in snap:
            self.restarts = snap["restarts"]
        if snap.get("facts"):
            self.facts.update(snap["facts"])
        if snap.get("up") and snap.get("conts") is not None:
            alive = {c["ID"][:12] for c in snap["conts"]}
            for d in (self.hist, self.facts):
                for cid in [c for c in d if c not in alive]:
                    del d[cid]
        if "stats" in snap:
            st, t = snap["stats"], time.time()
            for cid, v in st.items():
                if v.get("cpu") is not None:
                    self.hist.setdefault(cid, collections.deque(maxlen=HISTORY)).append((t, v["cpu"], v["mem"]))
            running = set(snap.get("running", st))
            self.stats = {cid: st.get(cid, self.stats.get(cid)) for cid in running
                          if st.get(cid, self.stats.get(cid)) is not None}
            if any(v.get("cpu") is not None for v in st.values()):
                self.total.append((t, sum((v.get("cpu") or 0.0) for v in self.stats.values())))
        if snap.get("logs") and snap["logs"][1] is not None:
            self.logs_text[snap["logs"][0]] = snap["logs"][1]

    def search(self, q):
        snap = self.snap
        if snap is None or time.monotonic() - snap.get("at", 0) > FRESH:
            snap = self.read()    # the list (and why the ones in trouble are); the stats come with the next reading
            if snap.get("facts"):
                self.facts.update(snap["facts"])
            self.snap = snap
        rows, self.view = self.rows(snap, q)
        return rows

    # ------------------------------------------------------------ the rows
    def budget(self):
        """The list's height (px): what fits before stacks fold into pills."""
        if self.page_h > 100:
            return self.page_h - 6
        return self.panel_h - 62 - 40 - 92 - 6     # before the list has a height: the panel's, less its bars

    def infos(self, conts):
        out = []
        for c in conts:
            cid = c["ID"][:12]
            r = self.restarts.get(cid, 0)
            had = self.facts.get(cid)
            # an inspect answer counts only for the state it was read in (a restarted container's old
            # health checks or exit code are no longer true)
            facts = had[2] if had is not None and had[0] == model.facts_key(c, r) else None
            out.append(model.Info(c, self.stats.get(cid), facts, r))
        return out

    def rows(self, snap, q):
        """(the rows for this reading and filter, the view: what the strip,
        the headers and the pills show). No widgets: also runs in search()'s thread."""
        if not snap["up"]:
            return [Row("Docker isn't running", "Enter starts it (docker.service)", icon=STATES["stopped"][2],
                        color="gray", data={"kind": "start", "key": "start"})], None
        everyone = self.infos(snap["conts"])
        infos = [i for i in everyone if matches(q, f"{i.name} {i.c.get('Image', '')} {i.stack}") and self.shown(i)]
        groups = {}
        for i in infos:
            groups.setdefault(i.stack, []).append(i)
        order, opened = model.plan(infos, self.budget(), self.overrides, all_open=bool(q or self.only),
                                   expanded=self.expanded)
        hot = model.busiest(everyone)
        view = {"infos": {i.id: i for i in everyone}, "groups": groups, "opened": opened, "order": order,
                "strip": model.strip(everyone), "hot": hot.id if hot else None}
        rows = []
        trouble = sorted([i for i in infos if i.trouble], key=lambda i: (model.RANK[i.state], i.name.lower()))
        if trouble:
            rows.append(Head("Needs you", len(trouble), "worst first", data={"kind": "needs", "key": "h:needs"}))
            rows += [self.row(i, tag=True) for i in trouble]
        folded = []
        for s in order:
            if s not in opened:
                folded.append(s)
                continue
            items = groups[s]
            rows.append(Head(s or "no stack", len(items), "", data={"kind": "stack", "stack": s, "key": f"h:{s}"}))
            live, dead = model.members_order(items, self.sort_by)
            rows += [self.row(i) for i in live]
            if dead and s in self.expanded:
                rows += [self.row(i) for i in dead]
            elif dead:
                rows.append(Row(f"{len(dead)} stopped", ", ".join(i.name for i in dead), icon=STATES["stopped"][2],
                                color="gray", dim=True,
                                data={"kind": "stopped", "stack": s, "key": f"s:{s}",
                                      "names": [i.name for i in dead]}))
        if folded:
            title = "Folded" if opened else "Stacks"
            rows.append(Head(title, len(folded), "opens", data={"kind": "folded", "key": "h:folded"}))
            for k in range(0, len(folded), 2):
                pair = folded[k:k + 2]
                rows.append(Row(" ".join(s or "no stack" for s in pair), "", data={
                    "kind": "pills", "stacks": pair, "key": "p:" + "|".join(pair)}))
        return rows, view

    def row(self, i, tag=False):
        st = i.state
        word, color, icon = STATES[st]
        c = i.c
        if st in TROUBLE:
            text = model.reason(c, st, i.facts, i.restarts)
            col = self.colors["yellow" if st == "restarting" else "red"]
            sub = f"<span foreground='{col}'>{GLib.markup_escape_text(text)}</span>"
        elif st == "stopped":
            code, when = model.exit_code(c, i.facts), model.ago(c, i.facts)
            sub = GLib.markup_escape_text(" · ".join(x for x in ("Stopped", f"exit {code}" if code is not None
                                                                 else "", when) if x))
        else:
            up = model.uptime(c)
            sub = GLib.markup_escape_text(f"{word} · {up}" if up else word)
        return Row(GLib.markup_escape_text(i.name), sub, icon=icon, color=color, markup=True, dim=st == "stopped",
                   data={"kind": "c", "key": f"c:{i.id}", "tag": tag, "state": st, **c})

    @staticmethod
    def skeleton(rows):
        """What the list looks like apart from its changing words and figures:
        two lists with the same skeleton are updated in place, never rebuilt."""
        out = []
        for r in rows:
            d = r.data or {}
            if isinstance(r, Section):
                out.append(("h", d.get("key", r.title), r.count if d.get("kind") != "folded" else r.title))
            elif d.get("kind") == "c":
                out.append(("r", d.get("key"), d.get("state"), d.get("tag"), d.get("Names")))
            else:
                out.append((d.get("kind"), d.get("key"), r.title))
        return out

    # ------------------------------------------------------------ patra's own row widgets
    def build_row(self, r):
        """patra's widget for one of its rows (core's row widget is replaced by
        it). The same row (same container, state and place) gets back the
        widget it had: a reopen or a rebuild builds only what's new."""
        d = r.data or {}
        kind = d.get("kind")
        skel = self.skeleton([r])[0]
        v = self.row_cache.get(skel)
        if v is not None:
            old = v.root.get_parent()
            if old is not None:
                old.set_child(None)
            self.row_cache.move_to_end(skel)
            self.update_view(v, r)
            return v.root
        if kind == "c":
            v = widgets.ContainerRow(d["state"], d.get("tag"))
        elif kind == "needs":
            v = widgets.Heading("Needs you", "red", "worst first ·", "]t")
        elif kind == "folded":
            v = widgets.Heading(r.title, "", "opens", "za", cap_first=True)
        elif kind == "stack":
            v = widgets.StackHeader()
        elif kind == "stopped":
            v = widgets.StoppedLine()
        elif kind == "pills":
            v = widgets.PillLine(len(d["stacks"]), self.pill_clicked)
        else:
            return None
        v.data = d
        v.root.add_css_class(f"patra-k-{kind}")
        self.update_view(v, r)
        self.row_cache[skel] = v
        while len(self.row_cache) > 160:
            self.row_cache.popitem(last=False)
        return v.root

    def update_view(self, v, r):
        view, d = self.view, r.data or {}
        if view is None:
            return
        kind = d.get("kind")
        if kind == "c":
            i = view["infos"].get(d["ID"][:12])
            if i is not None:
                v.update(i, self.hist.get(i.id), view["hot"] == i.id, r.subtitle)
        elif kind in ("needs", "folded"):
            v.update(r.count)
        elif kind == "stack":
            v.update(d["stack"], view["groups"].get(d["stack"], []))
        elif kind == "stopped":
            v.update(d["names"])
        elif kind == "pills":
            v.update(d["stacks"], view["groups"])

    def adopt(self):
        """patra's widgets into the list rows core built (the first ones, and
        more as you scroll or move down): core's own row widget is replaced
        once per row, before the frame that shows it."""
        p = self.panel
        lst = getattr(p, "list", None)
        if lst is None:
            return
        rows = getattr(p, "pending_rows", [])
        child, k = lst.get_first_child(), 0
        while child is not None and k < len(rows):
            inner = child.get_child()
            if not hasattr(inner, "_patra"):
                w = self.build_row(rows[k])
                if w is not None:
                    child.set_child(w)
            child, k = child.get_next_sibling(), k + 1

    def watch_scroll(self):
        p = self.panel
        if p is None or getattr(p, "_patra_scroll", False) or not hasattr(p, "scroll"):
            return
        p._patra_scroll = True
        adj = p.scroll.get_vadjustment()
        adj.connect("value-changed", lambda *_: self.adopt())
        adj.connect("notify::page-size", lambda a, _p: self.page_size(a))

    def page_size(self, adj):
        h = int(adj.get_page_size())
        if h > 100 and abs(h - self.page_h) > 2:
            first = self.page_h == 0
            self.page_h = h
            if not first or abs(h - 6 - self.budget()) > 4:
                GLib.idle_add(lambda: (self.sync(), False)[1])

    def views(self):
        """(view, row) for every built row patra drew."""
        p = self.panel
        lst = getattr(p, "list", None)
        if lst is None:
            return
        rows = getattr(p, "pending_rows", [])
        child, k = lst.get_first_child(), 0
        while child is not None and k < len(rows):
            inner = child.get_child()
            v = getattr(inner, "_patra", None)
            if v is not None:
                yield v, rows[k]
            child, k = child.get_next_sibling(), k + 1

    def sync(self):
        """A reading onto the screen: when the list has the same rows, only
        the words, figures and lines that changed; else the list again (the
        selected item stays selected)."""
        p = self.panel
        if p is None or self.snap is None or not self.showing() or getattr(p, "in_flight", False):
            return
        rows, view = self.rows(self.snap, p.query())
        shown = getattr(p, "shown", None)
        if shown is None or len(shown) != len(rows) or self.skeleton(shown) != self.skeleton(rows):
            self.keep_selection()
            self.view = view
            if hasattr(p, "refresh_now"):
                p.refresh_now(keep_selection=True)
            else:
                self.refresh()
            return
        self.view = view
        built = list(self.views())
        for (v, old), new in zip(built, rows):
            if old.data is not None and new.data is not None:
                old.data.update(new.data)        # the shown row and the built one share this dict
            if isinstance(old, Section):
                old.count = new.count
            else:
                old.subtitle = new.subtitle
            self.update_view(v, new)
        for old, new in zip(shown, rows):
            if old.data is not None and new.data is not None and old.data is not new.data:
                old.data.update(new.data)
            if not isinstance(old, Section):
                old.subtitle = new.subtitle
        self.update_strip()
        self.update_card()

    # ------------------------------------------------------------ the strip
    def build_strip(self):
        """The four tiles over the list (the same widgets every time, updated)."""
        self.adopt()
        if self.want is not None:   # a rebuild patra asked for: the same item stays selected
            want, self.want = self.want, None
            GLib.idle_add(self.reselect, want, priority=GLib.PRIORITY_HIGH)
        if self.view is None:
            return None
        if self.strip_w is None:
            self.strip_w = widgets.Strip()
        root = self.strip_w.root
        if root.get_parent() is not None:
            root.get_parent().remove(root)
        self.update_strip()
        return root

    def update_strip(self):
        if self.strip_w is not None and self.view is not None:
            self.strip_w.update(self.view["strip"], [c for _t, c in self.total], self.host_mem)

    def header_extra(self):
        self.toptag = widgets.lbl("trouble first", "patra-toptag", valign=Gtk.Align.CENTER)
        self.set_toptag()
        return self.toptag

    def set_toptag(self):
        if self.toptag is None:
            return
        bits = [x for x in (self.only and f"only {self.only}", self.sort_by and f"by {self.sort_by}") if x]
        widgets.set_text(self.toptag, " · ".join(bits) if bits else "trouble first")

    def item_key(self, row):
        d = (row.data or {}) if row is not None else {}
        if d.get("kind") == "pills":
            return f"pill:{d['stacks'][min(self.pill_col, len(d['stacks']) - 1)]}"
        return d.get("key")

    def keep_selection(self):
        """The selected item stays selected through the next rebuild."""
        p = self.panel
        if p is not None and self.want is None:
            self.want = self.item_key(p.selected_row())
            self.want_index = p.sel

    def find(self, key):
        """(index in the list's items, pill column) of an item key, or (-1, 0)."""
        items = getattr(self.panel, "items", [])
        if key is None:
            return -1, 0
        if key.startswith("pill:"):
            s = key[5:]
            for k, (r, _w) in enumerate(items):
                d = r.data or {}
                if d.get("kind") == "pills" and s in d["stacks"]:
                    return k, d["stacks"].index(s)
            return -1, 0
        if key.startswith("stack:"):        # a stack just opened: its first row
            s = key[6:]
            for k, (r, _w) in enumerate(items):
                d = r.data or {}
                if d.get("kind") in ("c", "stopped") and not d.get("tag") and \
                        (d.get("stack") == s or (d.get("kind") == "c" and model.stack_of(d) == s)):
                    return k, 0
            return self.find(f"pill:{s}")
        for k, (r, _w) in enumerate(items):
            if (r.data or {}).get("key") == key:
                return k, 0
        if key.startswith("c:"):            # a container now in its stack's stopped line, or folded
            info = (self.view or {}).get("infos", {}).get(key[2:14])
            if info is not None:
                k, col = self.find(f"s:{info.stack}")
                return (k, col) if k >= 0 else self.find(f"pill:{info.stack}")
        return -1, 0

    def reselect(self, key):
        p = self.panel
        if p is None:
            return False
        if isinstance(key, tuple):          # (wanted, fallback)
            k, col = self.find(key[0])
            if k < 0:
                k, col = self.find(key[1])
        else:
            k, col = self.find(key)
        if k < 0:                           # it's gone (removed): its neighbour, where it was
            k, col = min(getattr(self, "want_index", 0), len(p.items) - 1), 0
            if k < 0:
                return False
        self.pill_col = col
        if k == p.sel:
            p.update_preview()
        else:
            p.select(k)
        return False

    # ------------------------------------------------------------ the preview
    def color_logs(self, text, n=14):
        """docker logs --timestamps → Pango lines (the last n): times dim, ERROR red, WARN yellow, INFO green."""
        out = []
        for line in [x for x in text.splitlines() if x.strip()][-n:]:
            ts, _, msg = line.partition(" ")
            stamp = ""
            if re.match(r"\d{4}-\d\d-\d\dT", ts):
                try:
                    stamp = datetime.fromisoformat(ts[:19] + "+00:00").astimezone().strftime("%H:%M:%S")
                except ValueError:
                    stamp = ts[11:19]
            else:
                msg = line
            msg = GLib.markup_escape_text(msg[:220])
            for pat, col in ((r"\b(ERROR|ERR|FATAL|CRITICAL|PANIC|error|fatal)\b|\[ERROR\]|\bkilled\b", "red"),
                             (r"\b(WARN|WARNING|warn|warning)\b|\[Warning\]", "yellow"), (r"\b(INFO|info)\b", "green")):
                msg, k = re.subn(pat, lambda m, c=col: f"<span foreground='{self.colors[c]}'>{m.group(0)}</span>",
                                 msg, count=1)
                if k:
                    break
            out.append((f"<span foreground='{self.colors['dim']}'>{stamp}</span> " if stamp else "") + msg)
        return out

    def preview_id(self):
        p = self.panel
        sel = p.selected_row() if p is not None else None
        c = (sel.data or {}) if sel is not None else {}
        return c.get("ID") if c.get("kind") == "c" else None

    def selected_pill_line(self):
        p = self.panel
        sel = p.sel if p is not None else -1
        if 0 <= sel < len(p.items):
            inner = p.items[sel][1].get_child()
            v = getattr(inner, "_patra", None)
            if isinstance(v, widgets.PillLine):
                return v
        return None

    def build_preview(self, row):
        """The selected container's live card (the same container gives back
        the same widgets, updated), or a folded stack's card."""
        self.adopt()
        d = row.data or {}
        kind = d.get("kind")
        if kind == "start":
            return ui.vbox(ui.title("Docker"),
                           ui.notice("Docker isn't running", "patra never starts it by itself and reads nothing "
                                     "until it runs. Enter starts it (docker.service).", "yellow"), spacing=12)
        if kind in ("pills", "stopped"):
            line = self.selected_pill_line() if kind == "pills" else None
            if kind == "pills":
                self.pill_col = max(0, min(self.pill_col, len(d["stacks"]) - 1))
                if line is not None:
                    line.set_col(self.pill_col)
            s = d["stacks"][self.pill_col] if kind == "pills" else d["stack"]
            if self.stack_card is None:
                self.stack_card = widgets.StackCard(self)
            card = self.stack_card
            if card.root.get_parent() is not None:
                card.root.get_parent().remove(card.root)
            items = (self.view or {}).get("groups", {}).get(s, [])
            if kind == "stopped":
                items = [i for i in items if i.state == "stopped"]
            card.update(s, items, opened=kind == "stopped")
            return card.root
        if kind != "c":
            return None
        cid = d["ID"]
        info = (self.view or {}).get("infos", {}).get(cid[:12])
        if info is None:
            info = model.Info(d)
        key = (cid, d.get("State") == "running")
        card = self.cards.get(key)
        if card is None:
            card = self.cards[key] = widgets.LiveCard(self, info)
            while len(self.cards) > 4:
                self.cards.popitem(last=False)
        self.cards.move_to_end(key)
        if card.root.get_parent() is not None:
            card.root.get_parent().remove(card.root)
        self.fill_card(card, info)
        if cid not in self.logs_text:
            self.fetch_logs(cid)
        return card.root

    def fill_card(self, card, info):
        hot = (self.view or {}).get("hot") == info.id
        card.update(info, list(self.hist.get(info.id, ())), self.logs_text.get(info.c["ID"]), time.time(), hot)

    def update_card(self):
        p = self.panel
        sel = p.selected_row() if p is not None else None
        d = (sel.data or {}) if sel is not None else {}
        if d.get("kind") == "c":
            card = self.cards.get((d["ID"], d.get("State") == "running"))
            info = (self.view or {}).get("infos", {}).get(d["ID"][:12])
            if card is not None and info is not None and card.root.get_parent() is not None:
                self.fill_card(card, info)
        elif d.get("kind") in ("pills", "stopped") and self.stack_card is not None:
            s = d["stacks"][min(self.pill_col, len(d["stacks"]) - 1)] if d["kind"] == "pills" else d["stack"]
            items = (self.view or {}).get("groups", {}).get(s, [])
            if d["kind"] == "stopped":
                items = [i for i in items if i.state == "stopped"]
            self.stack_card.update(s, items, opened=d["kind"] == "stopped")

    def fetch_logs(self, cid):
        """The preview's log lines now (one request), for a container just selected."""
        if cid in self.logs_busy:
            return
        self.logs_busy.add(cid)
        api = self.api

        def work():
            text = engine.logs(cid, 6) if api else None
            return cli_logs(cid) if text is None else text

        def got(text):
            self.logs_busy.discard(cid)
            if isinstance(text, Exception):
                return
            self.logs_text[cid] = text or ""
            self.update_card()
        self.background(work, got)

    # ------------------------------------------------------------ actions
    def do(self, c, verb):
        self.set_status(f"{verb} {c['Names']}…")
        api = self.api

        def work():
            r = engine.action(c["ID"], verb) if api else None
            if r is None:
                code, _ = util.run(["docker", verb, c["ID"]], timeout=60)
                r = (code == 0, "")
            return r

        def done(r):
            ok = isinstance(r, tuple) and r[0]
            self.set_status("" if ok else f"{verb} failed" + (f": {r[1]}" if isinstance(r, tuple) and r[1] else ""),
                            None if ok else "bad")
            self.logs_text.pop(c["ID"], None)
            self.events_at = 0.0       # the restarts again with the next reading
            self.kick()
        self.background(work, done)

    def remove(self, c):
        """Asks first (y removes, any other key keeps it): it can't be undone."""
        if c["State"] == "running":
            self.set_status("stop it first (x)", "bad")
            return
        self.confirm(f"Remove {c['Names']}? It can't be undone.", lambda: self.do(c, "rm"))

    def term(self, cmd, title):
        if os.path.basename(self.terminal) == "kitty":
            util.spawn(["kitty", "--title", title, "-e", *cmd])
        else:
            util.spawn([self.terminal, "-e", *cmd])

    def shell(self, c):
        if c["State"] != "running":
            self.set_status("start it first (x)", "bad")
            return
        self.term(["docker", "exec", "-it", c["ID"], "sh", "-c", "command -v bash >/dev/null && exec bash || exec sh"],
                  f"{c['Names']} shell")
        self.close()

    def logs(self, c):
        self.term(["docker", "logs", "-f", "--tail", "200", c["ID"]], f"{c['Names']} logs")
        self.close()

    def activate(self, row, mods):
        c = row.data or {}
        if c.get("kind") == "start":
            util.spawn(["docker", "info"])  # socket activation starts the daemon
            self.set_status("starting Docker…")
            self.kick()
            return False
        if c.get("kind") == "c":
            self.logs(c)
        elif c.get("kind") in ("pills", "stopped"):
            self.v_fold(1, "toggle")
        return False

    # ------------------------------------------------------------ vim keys
    def keys(self, tab):
        return vim.keys(tab)

    def selected(self):
        """The selected container, or None (with a word why)."""
        row = self.panel.selected_row() if self.panel else None
        c = (row.data or {}) if row is not None else {}
        if c.get("kind") == "stopped":         # a stack's stopped members as one line: one is that one
            group = (self.view or {}).get("groups", {}).get(c["stack"], [])
            dead = [i for i in group if i.state == "stopped"]
            if len(dead) == 1:
                return {"kind": "c", **dead[0].c}
            self.set_status(f"{len(dead)} containers here: za shows them", "bad", clear_after=4)
            return None
        if c.get("kind") != "c":
            self.set_status("no container selected", "bad", clear_after=4)
            return None
        return c

    def shown(self, i):
        if self.only == "running":
            return i.c.get("State") == "running"
        if self.only == "stopped":
            return i.c.get("State") != "running"
        if self.only == "trouble":
            return i.trouble
        return True

    def v_down(self, n, _a):
        self.step(max(1, n), 1)

    def v_up(self, n, _a):
        self.step(max(1, n), -1)

    def step(self, n, d):
        """j / k: down / up the list, through the two pills of a pill line one by one."""
        p = self.panel
        if p is None:
            return
        if getattr(p, "searching", False) and p.modal is not None:   # the rows are on their way: then
            p.modal.deferred.append((Bind("j" if d > 0 else "k", lambda _n, _a: self.step(n, d)), 1))
            return
        for _ in range(n):
            row = p.selected_row()
            dd = (row.data or {}) if row is not None else {}
            if dd.get("kind") == "pills":
                col = self.pill_col + d
                if 0 <= col < len(dd["stacks"]):
                    self.pill_col = col
                    p.update_preview()
                    continue
            k = p.sel + d
            if k < 0 or (k >= len(p.items) and p.built >= len(p.pending_rows)):
                break
            if 0 <= k < len(p.items):
                nd = p.items[k][0].data or {}
                if nd.get("kind") == "pills":
                    self.pill_col = 0 if d > 0 else len(nd["stacks"]) - 1
            p.move(d)

    def v_top(self, n, _a):
        self.pill_col = 0
        self.panel.modal.c_top(n, _a)

    def v_bottom(self, n, _a):
        self.pill_col = 1
        self.panel.modal.c_bottom(n, _a)

    def pill_clicked(self, pill):
        p = self.panel
        line = getattr(pill, "line", None)
        if p is None or line is None:
            return
        self.pill_col = line.pills.index(pill)
        k = next((k for k, (_r, w) in enumerate(p.items) if w.get_child() is line.root), -1)
        if k >= 0:
            if k == p.sel:
                p.update_preview()
            else:
                p.select(k)

    def v_problem(self, n, arg):
        """]t / [t: the next / previous container that needs you (round the end)."""
        p = self.panel
        items = getattr(p, "items", [])
        probs = [k for k, (r, _w) in enumerate(items) if (r.data or {}).get("tag")]
        if not probs:
            self.set_status("nothing needs you", "ok", clear_after=3)
            return
        d = -1 if arg.startswith("-") else 1
        k = p.sel
        for _ in range(max(1, n)):
            nxt = [q for q in probs if (q > k if d > 0 else q < k)]
            k = (nxt[0] if d > 0 else nxt[-1]) if nxt else (probs[0] if d > 0 else probs[-1])
        p.select(k)

    def v_fold(self, _n, arg):
        """za / zR / zM: open or fold the selected stack, every stack."""
        p = self.panel
        view = self.view
        if p is None or view is None:
            return
        opened = view["opened"]
        stacks = list(view["groups"])
        row = p.selected_row()
        d = (row.data or {}) if row is not None else {}
        cur = self.item_key(row)
        if arg == "open":
            self.overrides = {s: True for s in stacks}
            self.want = (cur, f"stack:{self.stack_of_item(d)}")
            self.set_status("every stack open", "ok", clear_after=3)
        elif arg == "close":
            self.overrides = {s: False for s in stacks}
            self.expanded.clear()
            s = self.stack_of_item(d)
            self.want = (cur if d.get("tag") else f"pill:{s}", f"pill:{s}")
            self.set_status("every stack folded", "ok", clear_after=3)
        else:
            s = self.stack_of_item(d)
            if s is None:
                self.set_status("no stack here", "bad", clear_after=3)
                return
            if d.get("kind") == "stopped":
                self.expanded ^= {s}
                self.want = (f"s:{s}", f"stack:{s}") if s not in self.expanded else (f"stack:{s}", cur)
            elif s in opened:
                self.overrides[s] = False
                self.expanded.discard(s)
                self.want = (cur if d.get("tag") else f"pill:{s}", f"pill:{s}")
            else:
                if not any(not i.trouble for i in view["groups"].get(s, [])):
                    self.set_status(f"{s or 'no stack'}: only the ones above", "bad", clear_after=3)
                    return
                self.overrides[s] = True
                self.want = (cur if d.get("tag") else f"stack:{s}", f"stack:{s}")
        self.refresh()

    def stack_of_item(self, d):
        kind = d.get("kind")
        if kind == "pills":
            return d["stacks"][min(self.pill_col, len(d["stacks"]) - 1)]
        if kind == "stopped":
            return d["stack"]
        if kind == "c":
            return model.stack_of(d)
        return None

    def v_port(self, _n, _a):
        """Space o p: the container's first published port in the browser."""
        if not (c := self.selected()):
            return
        port = model.web_port(c)
        if port is None:
            self.set_status("no published port", "bad", clear_after=3)
            return
        url = f"http://localhost:{port}"
        util.spawn(["xdg-open", url])
        self.set_status(f"opened {url}", "ok", clear_after=3)

    def v_logs(self, _n, _a):
        if (c := self.selected()):
            self.logs(c)

    def v_shell(self, _n, _a):
        if (c := self.selected()):
            self.shell(c)

    def v_toggle(self, _n, _a):
        if (c := self.selected()):
            self.do(c, "stop" if c["State"] in ("running", "restarting") else "start")

    def v_restart(self, _n, _a):
        if (c := self.selected()):
            self.do(c, "restart")

    def v_remove(self, _n, _a):
        if (c := self.selected()):
            self.remove(c)

    def v_copy(self, _n, what):
        if not (c := self.selected()):
            return
        text = {"id": c["ID"], "ports": c.get("Ports", "")}.get(what, c["Names"])
        if not text:
            self.set_status("nothing to copy", "bad")
            return
        util.copy(text)
        self.set_status(f"copied {text[:40]}", "ok")

    def v_only(self, _n, what):
        self.keep_selection()
        self.only = "" if what == self.only else what
        self.set_status(f"only {self.only}" if self.only else "every container", "ok")
        self.set_toptag()
        self.refresh()

    def v_sort(self, _n, what):
        self.keep_selection()
        self.sort_by = "" if what == self.sort_by else what
        self.set_status(f"sorted by {self.sort_by}" if self.sort_by else "the usual order", "ok")
        self.set_toptag()
        self.refresh()
