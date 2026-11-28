"""patra.model: states, why a container needs you, the order, what folds, the strip (no GTK, no Docker:
the fake Engine API's made-up containers)."""
import importlib.util
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import fake_engine


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE.parent / "patra" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


engine = load("engine")
model = load("model")
GB, MB = 1024 ** 3, 1024 ** 2


def cont(name, state="running", status="Up 3 days", project="shop", ports=""):
    return {"ID": (name * 12)[:12], "Names": name, "Image": "example:1", "State": state, "Status": status,
            "Ports": ports, "Labels": f"com.docker.compose.project={project}" if project else ""}


class Scenario(unittest.TestCase):
    """A fake daemon with a scenario; infos() reads it like patra does (the list, inspect for the ones that need it)."""
    scenario = "mockup"

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.sock = os.path.join(self.dir.name, "d.sock")
        self.fake = fake_engine.Fake(self.sock, fake_engine.SCENARIOS[self.scenario]()).start()
        self.env = mock.patch.dict(os.environ, {"DOCKER_HOST": "unix://" + self.sock})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.fake.stop()
        self.dir.cleanup()

    def infos(self, cpu=None):
        with engine.Session() as s:
            conts = engine.containers(s)
            restarts = engine.restarts(10, s)
            out = []
            for c in conts:
                cid = c["ID"]
                r = restarts.get(cid, 0)
                facts = engine.inspect(cid, s) if model.needs_facts(c, r) else None
                stats = {"cpu": (cpu or {}).get(c["Names"], 1.0), "mem": 100 * MB, "limit": 1 * GB}
                out.append(model.Info(c, stats, facts, r))
        return out

    def by_name(self, infos):
        return {i.name: i for i in infos}


class Mockup(Scenario):
    def test_states_and_worst_first(self):
        infos = self.infos()
        st = {i.name: i.state for i in infos}
        self.assertEqual(st["blog-db"], "failed")
        self.assertEqual(st["shop-worker"], "restarting")
        self.assertEqual(st["shop-api"], "unhealthy")
        self.assertEqual(st["grafana"], "stopped")
        self.assertEqual(st["shop-postgres"], "healthy")
        trouble = sorted([i for i in infos if i.trouble], key=lambda i: (model.RANK[i.state], i.name))
        self.assertEqual([i.name for i in trouble], ["blog-db", "shop-worker", "shop-api"])

    def test_reasons_say_why(self):
        i = self.by_name(self.infos())
        db, worker, api = i["blog-db"], i["shop-worker"], i["shop-api"]
        self.assertEqual(model.reason(db.c, db.state, db.facts, db.restarts), "exit 137 · out of memory (512M) · 6 min ago")
        self.assertEqual(model.reason(worker.c, worker.state, worker.facts, worker.restarts),
                         "crash loop · 5× in 10 min · exit 1")
        self.assertEqual(model.reason(api.c, api.state, api.facts, api.restarts), "health check failing · 503 ×3")
        self.assertEqual(model.chip(db.c, db.state, db.facts), ("exit 137", "red"))
        self.assertEqual(model.chip(worker.c, worker.state, worker.facts, worker.restarts)[1], "yellow")
        self.assertIn("5 in 10 min", model.chip(worker.c, worker.state, worker.facts, worker.restarts)[0])
        self.assertIsNone(model.chip(api.c, api.state, api.facts))
        title, text, color = model.notice(api.c, api.state, api.facts, api.restarts)
        self.assertEqual((title, text, color), ("Health check failing", "GET /healthz → 503, the last 3 checks", "red"))
        self.assertEqual(model.notice(db.c, db.state, db.facts)[0], "Killed: out of memory")

    def test_only_the_ones_that_need_it_are_inspected(self):
        self.fake.command("reset")
        self.infos()
        self.assertEqual(self.fake.command("counts").get("inspect"), 3)

    def test_the_mockup_frame_folds_like_the_mockup(self):
        """At the panel's real list height the trouble stacks open and edge and the strays fold."""
        order, opened = model.plan(self.infos(), 467)
        self.assertEqual(order[:2], ["blog", "shop"])
        self.assertEqual(order[-1], "")
        self.assertEqual(opened, {"blog", "shop"})

    def test_a_tall_list_opens_everything_with_something_running(self):
        _order, opened = model.plan(self.infos(), 2000)
        self.assertEqual(opened, {"blog", "shop", "edge"})      # the strays are all stopped: a pill

    def test_overrides_and_all_open(self):
        infos = self.infos()
        _o, opened = model.plan(infos, 467, {"shop": False, "edge": True})
        self.assertNotIn("shop", opened)
        self.assertIn("edge", opened)
        _o, opened = model.plan(infos, 100, all_open=True)
        self.assertEqual(opened, {"blog", "shop", "edge", ""})

    def test_strip(self):
        s = model.strip(self.infos())
        self.assertEqual((s["need"], s["where"], s["running"], s["stacks"], s["stopped"], s["stopped_note"]),
                         (3, "blog, shop", 5, 3, 3, "3 strays"))

    def test_stack_summary(self):
        groups = {}
        for i in self.infos():
            groups.setdefault(i.stack, []).append(i)
        dots, ok, color, _cpu, _mem = model.stack_summary(groups["shop"])
        self.assertEqual((dots[:2], ok, color), (["yellow", "red"], "2/4 OK", "red"))
        self.assertEqual(model.stack_summary(groups[""])[1:3], ("3 stopped", "gray"))
        self.assertEqual(model.stack_summary(groups["edge"])[1:3], ("2/2", "green"))

    def test_a_restart_clears_it(self):
        self.fake.command("crash shop-postgres")
        st = self.by_name(self.infos())["shop-postgres"].state
        self.assertEqual(st, "restarting")
        cid = next(i.id for i in self.infos() if i.name == "shop-postgres")
        engine.action(cid, "restart")
        self.assertEqual(self.by_name(self.infos())["shop-postgres"].state, "healthy")

    def test_dying_while_open(self):
        self.fake.command("oom blog-web")
        i = self.by_name(self.infos())["blog-web"]
        self.assertEqual(i.state, "failed")
        self.assertTrue(model.reason(i.c, i.state, i.facts).startswith("exit 137 · out of memory"))


class Forty(Scenario):
    scenario = "forty"

    def test_forty_fold_to_one_screen(self):
        infos = self.infos(cpu={"es-node-1": 46})
        self.assertEqual(len(infos), 40)
        order, opened = model.plan(infos, 467)
        self.assertEqual(opened, set())                          # even the trouble stacks fold
        self.assertEqual(order[:2], ["blog", "shop"])            # the ones with trouble first
        self.assertEqual(len(order), 10)                         # nine stacks and the strays
        trouble = sum(1 for i in infos if i.trouble)
        h = model.H_SECTION + model.H_ROW * trouble + model.pills_height(len(order))
        self.assertLessEqual(h, 467)
        s = model.strip(infos)
        self.assertEqual((s["need"], s["running"], s["stacks"], s["stopped"], s["stopped_note"]),
                         (3, 30, 9, 7, "6 strays + 1"))
        self.assertEqual(model.busiest(infos).name, "es-node-1")

    def test_zR_opens_all(self):
        infos = self.infos()
        stacks = {i.stack for i in infos}
        _o, opened = model.plan(infos, 467, {s: True for s in stacks})
        self.assertEqual(opened, stacks)                         # the strays too: their stopped ones as one line
        _o, opened = model.plan(infos, 467, {s: False for s in stacks})
        self.assertEqual(opened, set())


class Healthy(Scenario):
    scenario = "healthy"

    def test_nothing_needs_you(self):
        infos = self.infos()
        self.assertFalse([i for i in infos if i.trouble])
        self.assertEqual(model.strip(infos)["need"], 0)
        _o, opened = model.plan(infos, 467)
        self.assertIn("blog", opened)                            # with room, it reads like a plain list


class Words(unittest.TestCase):
    def test_uptime_and_ago(self):
        self.assertEqual(model.uptime(cont("a", status="Up 12 minutes (unhealthy)")), "up 12 min")
        self.assertEqual(model.uptime(cont("a", status="Up About an hour")), "up about an hour")
        self.assertEqual(model.uptime(cont("a", status="Up 3 days")), "up 3 days")
        self.assertEqual(model.uptime(cont("a", "exited", "Exited (0) 2 days ago")), "")
        self.assertEqual(model.ago(cont("a", "exited", "Exited (137) 6 minutes ago")), "6 min ago")

    def test_exit_codes(self):
        self.assertEqual(model.state(cont("a", "exited", "Exited (0) 2 days ago")), "stopped")
        self.assertEqual(model.state(cont("a", "exited", "Exited (143) 2 days ago")), "stopped")
        self.assertEqual(model.state(cont("a", "exited", "Exited (1) 2 days ago")), "failed")
        self.assertEqual(model.state(cont("a", "exited", "Exited (0) 2 days ago"), facts={"oom": True}), "failed")
        self.assertEqual(model.state(cont("a"), restarts=3), "restarting")
        self.assertEqual(model.state(cont("a"), restarts=2), "running")
        self.assertEqual(model.state(cont("a", "dead", "Dead")), "failed")

    def test_ports(self):
        c = cont("a", ports="0.0.0.0:8080->80/tcp, [::]:8080->80/tcp, 5432/tcp")
        self.assertEqual(model.ports(c), [(8080, 80), (None, 5432)])
        self.assertEqual(model.port_text(model.first_port(c)), ":8080→80")
        self.assertEqual(model.port_text((8080, 80), spaced=True), ":8080 → 80")
        self.assertEqual(model.port_text((None, 5432)), ":5432")
        self.assertEqual(model.web_port(c), 8080)
        self.assertIsNone(model.web_port(cont("b", ports="5432/tcp")))

    def test_figures(self):
        self.assertEqual(model.fmt_cpu(29.4), "29%")
        self.assertEqual(model.fmt_cpu(2.14), "2.1%")
        self.assertEqual(model.fmt_mem(414 * MB), "414M")
        self.assertEqual(model.fmt_mem(1.4 * GB), "1.4G")
        self.assertEqual(model.fmt_mem(16 * GB), "16G")
        self.assertEqual(model.mem_parts(1 * GB), ("1", "GiB"))
        self.assertEqual(model.nice_ceiling(37), 50)

    def test_health_without_a_status_code(self):
        f = {"health": {"streak": 2, "outputs": ["", "timeout after 5s"]}}
        self.assertEqual(model.reason(cont("a", status="Up 1 hour (unhealthy)"), "unhealthy", f),
                         "health check failing · timeout after 5s ×2")

    def test_meminfo(self):
        with tempfile.NamedTemporaryFile("w", delete=False) as f:
            f.write("MemTotal:       16303420 kB\nMemFree: 1 kB\n")
        try:
            self.assertEqual(model.meminfo_total(f.name), 16303420 * 1024)
        finally:
            os.unlink(f.name)
        self.assertEqual(model.meminfo_total("/nonexistent"), 0)


if __name__ == "__main__":
    unittest.main()
