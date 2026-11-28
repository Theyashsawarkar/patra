"""patra's rows between readings: what may change in place and what rebuilds the list; the order,
the folds, search and sort together (needs Vyom on PYTHONPATH)."""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
try:
    import patra
except ImportError as e:   # no Vyom / GTK here
    patra = None
    why = str(e)


def cont(cid, name, state="running", status="Up 3 days", project="shop"):
    return {"ID": cid, "Names": name, "Image": "example:1", "State": state, "Status": status, "Ports": "",
            "Labels": f"com.docker.compose.project={project}" if project else ""}


@unittest.skipIf(patra is None, "patra can't be imported (Vyom on PYTHONPATH?)")
class Rows(unittest.TestCase):
    def setUp(self):
        self.p = patra.Plugin(None, {})
        self.p.page_h = 473        # the list's height in the real panel (467 px for rows)

    def rows(self, conts, q=""):
        return self.p.rows({"up": True, "conts": conts}, q)[0]

    def names(self, rows):
        return [r.data["Names"] for r in rows if (r.data or {}).get("kind") == "c"]

    def kinds(self, rows):
        return [(r.data or {}).get("kind") for r in rows]

    def test_uptime_ticking_by_is_an_update_in_place(self):
        a = self.rows([cont("a1", "web", status="Up 5 seconds"), cont("b2", "db")])
        b = self.rows([cont("a1", "web", status="Up 8 seconds"), cont("b2", "db")])
        self.assertNotEqual([getattr(r, "subtitle", "") for r in a], [getattr(r, "subtitle", "") for r in b])
        self.assertEqual(self.p.skeleton(a), self.p.skeleton(b))

    def test_a_container_dying_or_coming_rebuilds(self):
        a = self.rows([cont("a1", "web"), cont("b2", "db")])
        died = self.rows([cont("a1", "web", "exited", "Exited (1) 2 seconds ago"), cont("b2", "db")])
        more = self.rows([cont("a1", "web"), cont("b2", "db"), cont("c3", "cache")])
        self.assertNotEqual(self.p.skeleton(a), self.p.skeleton(died))
        self.assertNotEqual(self.p.skeleton(a), self.p.skeleton(more))

    def test_the_ones_that_need_you_come_first_with_their_stack(self):
        rows = self.rows([cont("a1", "web"), cont("b2", "db", "exited", "Exited (1) 1 minute ago"),
                          cont("c3", "api", status="Up 1 hour (unhealthy)")])
        self.assertEqual(self.kinds(rows)[:3], ["needs", "c", "c"])
        self.assertEqual(self.names(rows)[:2], ["db", "api"])          # exited before unhealthy
        self.assertTrue(rows[1].data["tag"])
        self.assertIn("exit 1", rows[1].subtitle)
        self.assertIn("web", self.names(rows))                         # its stack opened under them

    def test_sort_by_cpu_uses_the_last_reading(self):
        self.p.sort_by = "cpu"
        self.p.stats = {"a1": {"cpu": 1.0, "mem": 1, "limit": 2}, "b2": {"cpu": 50.0, "mem": 1, "limit": 2}}
        rows = self.rows([cont("a1", "web"), cont("b2", "db")])
        self.assertEqual(self.names(rows), ["db", "web"])
        self.p.sort_by = "name"
        self.assertEqual(self.names(self.rows([cont("a1", "web"), cont("b2", "db")])), ["db", "web"])

    def test_healthy_stacks_fold_into_pills_two_to_a_line(self):
        conts = [cont(f"{k:02d}{s}", f"{s}-{k}", project=s) for s in "abcdefg" for k in range(4)]
        rows = self.rows(conts)
        pills = [r for r in rows if (r.data or {}).get("kind") == "pills"]
        self.assertTrue(pills)
        self.assertTrue(all(len(r.data["stacks"]) <= 2 for r in pills))
        folded = sum(len(r.data["stacks"]) for r in pills)
        opened = sum(1 for r in rows if (r.data or {}).get("kind") == "stack")
        self.assertEqual(folded + opened, 7)
        self.p.overrides = {s: True for s in "abcdefg"}                 # zR
        self.assertFalse([r for r in self.rows(conts) if (r.data or {}).get("kind") == "pills"])
        self.p.overrides = {s: False for s in "abcdefg"}                # zM
        self.assertEqual(sum(len(r.data["stacks"]) for r in self.rows(conts) if (r.data or {}).get("kind") == "pills"), 7)

    def test_search_and_sort_together_open_what_matches(self):
        conts = [cont(f"{k:02d}{s}", f"{s}-svc{k}", project=f"stack{s}") for s in "abcdefg" for k in range(4)]
        self.p.stats = {c["ID"]: {"cpu": float(i), "mem": 1, "limit": 2} for i, c in enumerate(conts)}
        self.p.sort_by = "cpu"
        rows = self.rows(conts, "B SVC")                                # any case, words in any order
        self.assertEqual(self.names(rows), ["b-svc3", "b-svc2", "b-svc1", "b-svc0"])
        self.assertNotIn("pills", self.kinds(rows))
        self.assertEqual(self.names(self.rows(conts, "stackc"))[:1], ["c-svc3"])   # the stack's name too

    def test_stopped_members_are_one_line_until_za(self):
        rows = self.rows([cont("a1", "web"), cont("b2", "db", "exited", "Exited (1) 1 minute ago"),
                          cont("c3", "cron", "exited", "Exited (0) 2 days ago")])
        line = [r for r in rows if (r.data or {}).get("kind") == "stopped"]
        self.assertEqual(line[0].data["names"], ["cron"])
        self.p.expanded = {"shop"}
        self.assertIn("cron", self.names(self.rows([cont("a1", "web"), cont("c3", "cron", "exited",
                                                                              "Exited (0) 2 days ago")])))

    def test_the_view_has_the_strip(self):
        self.p.rows({"up": True, "conts": [cont("a1", "web"), cont("b2", "db", "exited", "Exited (0) 1 day ago", "")]},
                    "")
        _rows, view = self.p.rows({"up": True, "conts": [cont("a1", "web"),
                                                          cont("b2", "db", "exited", "Exited (0) 1 day ago", "")]}, "")
        s = view["strip"]
        self.assertEqual((s["need"], s["running"], s["stopped"], s["stopped_note"]), (0, 1, 1, "1 stray"))

    def test_docker_down_is_one_row(self):
        rows, view = self.p.rows({"up": False, "conts": []}, "")
        self.assertEqual((len(rows), rows[0].data["kind"], view), (1, "start", None))


if __name__ == "__main__":
    unittest.main()
