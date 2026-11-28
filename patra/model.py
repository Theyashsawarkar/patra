"""What patra shows, worked out from Docker's answers: each container's
state, why it needs you, the order of the list, which stacks fold, the
strip's figures. No GTK and no Docker here (the unit tests run it alone).

A container is a dict like `docker ps --format '{{json .}}'` gives (ID,
Names, Image, State, Status, Ports, Labels as text). `facts` is what
inspect added for the few containers that need it (engine.inspect), and
`restarts` how often it died in the last ten minutes (the events).
"""
import math
import re
import time

CRASH = 3             # deaths in the window that make a running container a crash loop
WINDOW_MIN = 10       # the restarts' window, in minutes

TROUBLE = ("failed", "restarting", "unhealthy")
RANK = {"failed": 0, "restarting": 1, "unhealthy": 2}

# (word, colour, Nerd Font icon) for each state. Red is broken, yellow
# restarting, green fine, grey stopped.
STATES = {"failed": ("Exited", "red", "\U000f0156"), "restarting": ("Restarting", "yellow", "\U000f0450"),
          "unhealthy": ("Unhealthy", "red", "\U000f0028"), "healthy": ("Healthy", "green", "\U000f05e0"),
          "running": ("Running", "green", "\U000f040a"), "paused": ("Paused", "yellow", "\U000f03e4"),
          "stopped": ("Stopped", "gray", "\U000f04db")}

# Heights in the list (px), for working out what fits: patra's style.css
# gives the rows these sizes.
H_SECTION, H_ROW, H_STOPPED, H_PILLS = 30, 44, 35, 45
HOT = 20.0            # a running container over this much CPU stands out (peach)


# ------------------------------------------------------------------ one container
def labels(c):
    return dict(kv.split("=", 1) for kv in (c.get("Labels") or "").split(",") if "=" in kv)


def stack_of(c):
    return labels(c).get("com.docker.compose.project", "")


def exit_code(c, facts=None):
    """The last exit code: from inspect, else from the status text ("Exited (137) 6 minutes ago")."""
    if facts and facts.get("exit") is not None:
        return facts["exit"]
    m = re.search(r"(?:Exited|Restarting) \((-?\d+)\)", c.get("Status") or "")
    return int(m.group(1)) if m else None


def state(c, restarts=0, facts=None):
    """failed, restarting, unhealthy (they need you), healthy, running, paused or stopped."""
    st, status = c.get("State", ""), c.get("Status") or ""
    if st == "restarting":
        return "restarting"
    if st == "running":
        if restarts >= CRASH:
            return "restarting"          # it keeps dying and coming back: a crash loop
        if "(unhealthy)" in status or (facts or {}).get("health", {}).get("status") == "unhealthy":
            return "unhealthy"
        return "healthy" if "(healthy)" in status else "running"
    if st == "paused":
        return "paused"
    if st == "dead":
        return "failed"
    if st == "exited":
        code = exit_code(c, facts)
        if (facts or {}).get("oom"):
            return "failed"
        return "stopped" if code in (0, None, 130, 143) else "failed"
    return "stopped"


def needs_facts(c, restarts=0):
    """Is inspect worth asking for this one (to say why it needs you)?"""
    st = c.get("State", "")
    if st in ("restarting", "dead") or restarts:
        return True
    if st == "running":
        return "(unhealthy)" in (c.get("Status") or "")
    return st == "exited" and exit_code(c) not in (0, None)


def facts_key(c, restarts=0):
    """What a cached inspect answer is good for: it's asked again when this changes."""
    status = re.sub(r"\d+ \w+ ago|Up .*?(?= \(|$)|About an? \w+ ago", "", c.get("Status") or "")
    return c.get("State", ""), status.strip(), min(restarts, CRASH)


def short_words(text):
    """Docker's "12 minutes" as "12 min" (and seconds, hours)."""
    t = text.strip()
    t = re.sub(r"^About", "about", t)
    t = re.sub(r"^Less than a second", "<1 s", t)
    for long, short in ((r"(\d+) minutes?\b", r"\1 min"), (r"(\d+) seconds?\b", r"\1 s"), (r"(\d+) hours?\b", r"\1 h")):
        t = re.sub(long, short, t)
    return t


def uptime(c):
    """ "up 12 min" from "Up 12 minutes (unhealthy)", or "" when it isn't up."""
    m = re.match(r"Up (.*?)(?: \((?:un)?healthy\)| \(health: starting\)| \(Paused\))?$", c.get("Status") or "")
    return f"up {short_words(m.group(1))}" if m else ""


def ago(c, facts=None, now=None):
    """How long ago it stopped: "6 min ago" (from the status, else inspect's FinishedAt)."""
    m = re.search(r"\) (.+ ago)$", c.get("Status") or "")
    if m:
        return short_words(m.group(1))
    fin = (facts or {}).get("finished")
    if fin:
        return f"{duration(max(0.0, (now or time.time()) - fin))} ago"
    return ""


def duration(sec):
    sec = int(sec)
    if sec < 60:
        return f"{sec} s"
    if sec < 3600:
        return f"{max(1, round(sec / 60))} min"
    if sec < 48 * 3600:
        return f"{sec // 3600} h"
    return f"{sec // 86400} days"


def ports(c):
    """[(public or None, private)] from the ports text, each once."""
    out = []
    for p in (c.get("Ports") or "").split(","):
        p = p.strip()
        m = re.match(r"(?:\[?[\d.:a-f]*\]?:(\d+)->)?(\d+)(?:-\d+)?/\w+", p)
        if m:
            item = (int(m.group(1)) if m.group(1) else None, int(m.group(2)))
            if item not in out:
                out.append(item)
    return out


def port_text(p, spaced=False):
    pub, priv = p
    if pub is None:
        return f":{priv}"
    arrow = " → " if spaced else "→"
    return f":{pub}" if pub == priv else f":{pub}{arrow}{priv}"


def first_port(c):
    ps = ports(c)
    pub = [p for p in ps if p[0]]
    return (pub or ps or [None])[0]


def web_port(c):
    """The first published port (for the browser), or None."""
    return next((p[0] for p in ports(c) if p[0]), None)


# ------------------------------------------------------------------ figures
def fmt_cpu(v):
    if v is None:
        return "…"
    return f"{v:.0f}%" if v >= 10 else f"{v:.1f}%"


def fmt_mem(n):
    """Bytes as the list writes them: "414M", "1.4G", "12G"."""
    if n is None:
        return "…"
    mib = n / 1024 ** 2
    if mib >= 1024:
        g = mib / 1024
        return f"{g:.0f}G" if g >= 10 else f"{g:.1f}G"
    return f"{mib:.0f}M" if mib >= 1 else f"{n / 1024:.0f}K"


def mem_parts(n):
    """(figure, unit) for the big memory figure: ("414", "MiB"), ("1.4", "GiB")."""
    mib = (n or 0) / 1024 ** 2
    if mib >= 1024:
        g = mib / 1024
        return (f"{g:.0f}" if g >= 10 or g == int(g) else f"{g:.1f}"), "GiB"
    return f"{mib:.0f}", "MiB"


def mem_long(n):
    a, b = mem_parts(n)
    return f"{a} {b}"


def nice_ceiling(v):
    """A round top for a chart's scale: 1, 2, 5, 10, 20, 50…"""
    if v <= 0:
        return 1.0
    e = 10 ** math.floor(math.log10(v))
    for m in (1, 2, 5, 10):
        if v <= m * e:
            return m * e
    return 10 * e


# ------------------------------------------------------------------ why it needs you
def health_code(facts):
    """The failing check's answer in a word: an HTTP status in its output ("503"), else its exit code."""
    h = (facts or {}).get("health") or {}
    for out in reversed(h.get("outputs") or ()):
        m = re.search(r"\b([45]\d\d)\b", out or "")
        if m:
            return m.group(1)
    outs = [o for o in (h.get("outputs") or ()) if o and o.strip()]
    if outs:
        line = outs[-1].strip().splitlines()[-1]
        return line[:28] + ("…" if len(line) > 28 else "")
    return ""


def reason(c, st, facts=None, restarts=0, now=None):
    """One line on why it needs you ("exit 137 · out of memory (512M) · 6 min ago"), or ""."""
    f = facts or {}
    if st == "failed":
        code = exit_code(c, f)
        parts = [f"exit {code}" if code is not None else "dead"]
        if f.get("oom"):
            parts.append(f"out of memory ({fmt_mem(f['mem_limit'])})" if f.get("mem_limit") else "out of memory")
        elif code == 137:
            parts.append("killed")
        elif f.get("error"):
            parts.append(f["error"][:40])
        when = ago(c, f, now)
        if when:
            parts.append(when)
        return " · ".join(parts)
    if st == "restarting":
        code = exit_code(c, f)
        n = restarts or 0
        parts = ["crash loop", f"{n}× in {WINDOW_MIN} min"] if n >= 2 else ["restarting"]
        if code is not None:
            parts.append(f"exit {code}")
        return " · ".join(parts)
    if st == "unhealthy":
        h = f.get("health") or {}
        what, streak = health_code(f), h.get("streak") or 0
        if what and streak:
            return f"health check failing · {what} ×{streak}"
        return f"health check failing · {what}" if what else "health check failing"
    return ""


def chip(c, st, facts=None, restarts=0):
    """(text, colour) at a problem row's right end, or None: the exit code, the restarts."""
    if st == "failed":
        code = exit_code(c, facts)
        return (f"exit {code}" if code is not None else "dead"), "red"
    if st == "restarting":
        n = restarts or (facts or {}).get("restarts") or 0
        return (f"\U000f0450 {n} in {WINDOW_MIN} min" if restarts else f"\U000f0450 {n}"), "yellow"
    return None


def health_url(facts):
    """ "GET /healthz" from the health check's command, when it calls a URL."""
    test = ((facts or {}).get("health") or {}).get("test") or ""
    m = re.search(r"https?://[^/\s'\"]+(/[^\s'\"]*)", test)
    return f"GET {m.group(1)}" if m else ""


def notice(c, st, facts=None, restarts=0, now=None):
    """(title, text, colour) for the live card when something's wrong, or None."""
    f = facts or {}
    if st == "failed":
        code, when = exit_code(c, f), ago(c, f, now)
        if f.get("oom"):
            lim = f" at its {mem_long(f['mem_limit'])} limit" if f.get("mem_limit") else ""
            return "Killed: out of memory", f"The kernel stopped it{lim}{', ' + when if when else ''} (exit {code}).", "red"
        if code == 137:
            return "Killed", f"Something killed it (exit 137){', ' + when if when else ''}.", "red"
        extra = f": {f['error']}" if f.get("error") else ""
        return "Exited with an error", f"exit {code}{', ' + when if when else ''}{extra}", "red"
    if st == "restarting":
        code = exit_code(c, f)
        if restarts >= 2:
            last = f", the last with exit {code}" if code is not None else ""
            return "Crash loop", f"It exited {restarts} times in {WINDOW_MIN} min{last}.", "yellow"
        return "Restarting", f"Docker is starting it again (exit {code}).", "yellow"
    if st == "unhealthy":
        h = f.get("health") or {}
        what, url, streak = health_code(f), health_url(f), h.get("streak") or 0
        head = f"{url} → {what}" if url and what else (what or "The check fails")
        tail = f", the last {streak} checks" if streak > 1 else ""
        return "Health check failing", head + tail, "red"
    return None


# ------------------------------------------------------------------ the whole list
class Info:
    """One container as the list needs it (worked out once per reading)."""
    __slots__ = ("c", "cpu", "facts", "id", "limit", "mem", "name", "restarts", "stack", "state")

    def __init__(self, c, stats=None, facts=None, restarts=0):
        self.c, self.id, self.name = c, c["ID"][:12], c["Names"]
        self.stack = stack_of(c)
        self.facts, self.restarts = facts, restarts
        self.state = state(c, restarts, facts)
        st = stats or {}
        live = c.get("State") == "running"
        self.cpu = st.get("cpu") if live else None
        self.mem = st.get("mem") if live else None
        self.limit = (facts or {}).get("mem_limit") or st.get("limit") or None

    @property
    def trouble(self):
        return self.state in TROUBLE

    @property
    def up(self):
        return self.c.get("State") in ("running", "paused") and not self.trouble


def stack_order(groups, trouble_stacks):
    """Stacks with trouble first, then by name; the containers without a stack last."""
    return sorted(groups, key=lambda s: (s not in trouble_stacks, s == "", s.lower()))


def members_order(items, sort_by=""):
    """An open stack's rows: the running ones (Space s's order, else by name), then the stopped."""
    def key(i):
        if sort_by == "cpu":
            return (-(i.cpu or 0.0), i.name)
        if sort_by == "mem":
            return (-(i.mem or 0.0), i.name)
        return (i.name.lower(),)
    live = sorted([i for i in items if i.up], key=key)
    dead = sorted([i for i in items if not i.up and not i.trouble], key=lambda i: i.name.lower())
    return live, dead


def open_height(items, expanded=False):
    live, dead = members_order(items)
    h = H_SECTION + H_ROW * len(live)
    if dead:
        h += H_ROW * len(dead) if expanded else H_STOPPED
    return h


def pills_height(n):
    return H_SECTION + H_PILLS * math.ceil(n / 2) if n else 0


def plan(infos, budget, overrides=None, all_open=False, expanded=()):
    """Which stacks show opened: the user's za / zR / zM first (overrides:
    {stack: True open / False folded}); else, in order, each stack that
    still fits in `budget` px with the rest folded to pills under it.
    Stacks with nothing to show besides their problems, and stopped ones,
    fold. Returns (order, set of open stacks)."""
    overrides = overrides or {}
    groups = {}
    for i in infos:
        groups.setdefault(i.stack, []).append(i)
    bad = {i.stack for i in infos if i.trouble}
    order = stack_order(groups, bad)
    trouble = [i for i in infos if i.trouble]
    used = (H_SECTION + H_ROW * len(trouble)) if trouble else 0
    opened, auto = set(), True
    folded = [s for s in order]

    def showable(s):
        return any(not i.trouble for i in groups[s]) and any(i.up for i in groups[s]) or s in expanded

    for s in order:
        want = overrides.get(s)
        if all_open:
            want = True if any(not i.trouble for i in groups[s]) else want
        if want is None:
            if not auto or not showable(s):
                continue
            rest = len(folded) - 1
            if used + open_height(groups[s], s in expanded) + pills_height(rest) > budget:
                auto = False      # this one doesn't fit: it and the ones after it fold
                continue
            want = True
        if want and any(not i.trouble for i in groups[s]):
            opened.add(s)
            folded.remove(s)
            used += open_height(groups[s], s in expanded)
    return order, opened


def strip(infos):
    """The strip's figures: {need, stacks_in_trouble, running, stacks, stopped, stopped_note, cpu, mem}."""
    trouble = [i for i in infos if i.trouble]
    hit = sorted({i.stack for i in trouble}, key=lambda s: (s == "", s.lower()))
    names = [s or "no stack" for s in hit]
    where = ", ".join(names[:3]) + (f" +{len(names) - 3}" if len(names) > 3 else "")
    running = [i for i in infos if i.up]
    stopped = [i for i in infos if i.state == "stopped"]
    strays = sum(1 for i in stopped if not i.stack)
    inside = len(stopped) - strays
    if not stopped:
        note = "none"
    elif strays and inside:
        note = f"{strays} {'stray' if strays == 1 else 'strays'} + {inside}"
    elif strays:
        note = f"{strays} {'stray' if strays == 1 else 'strays'}"
    else:
        note = f"in {len({i.stack for i in stopped})} {'stack' if len({i.stack for i in stopped}) == 1 else 'stacks'}"
    stacks = len({i.stack for i in infos if i.stack})
    cpu = sum(i.cpu or 0.0 for i in infos)
    mem = sum(i.mem or 0.0 for i in infos)
    return {"need": len(trouble), "where": where, "running": len(running), "stacks": stacks,
            "stopped": len(stopped), "stopped_note": note, "cpu": cpu, "mem": mem}


def stack_summary(items):
    """(dots: [colour], ok text, ok colour, cpu, mem) for a stack's header or pill."""
    bad = sum(1 for i in items if i.trouble)
    up = sum(1 for i in items if i.up)
    n = len(items)
    dots = [STATES[i.state][1] for i in sorted(items, key=lambda i: (RANK.get(i.state, 3), not i.up, i.name))]
    cpu = sum(i.cpu or 0.0 for i in items)
    mem = sum(i.mem or 0.0 for i in items)
    if all(i.state == "stopped" for i in items):
        return dots, f"{n} stopped", "gray", cpu, mem
    if bad:
        return dots, f"{n - bad}/{n} OK", "red", cpu, mem
    return dots, f"{up}/{n}", "green" if up == n else "", cpu, mem


def busiest(infos):
    """The running container that stands out (over HOT % CPU), or None."""
    live = [i for i in infos if i.up and i.cpu is not None]
    top = max(live, key=lambda i: i.cpu, default=None)
    return top if top is not None and top.cpu >= HOT else None


def meminfo_total(path="/proc/meminfo"):
    try:
        with open(path) as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return 0
