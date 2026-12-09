"""Unit tests for usage_audit.py using tiny synthetic transcripts (all content made up)."""

import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import usage_audit as T  # noqa: E402

SR = "<system-reminder>\n"
STARTUP_A = [{"type": "text", "text": SR + "fake claude md " * 40},
             {"type": "text", "text": SR + "fake git status"},
             {"type": "text", "text": SR + "fake attribution"}]
STARTUP_B = [{"type": "text", "text": SR + "a different fake claude md " * 40}] + STARTUP_A[1:]
LATER = {"role": "system", "content": [{"type": "text", "text": "fake environment " * 100}]}
SECRET_PATH = "/home/someone/secret-project/notes.txt"
DAY = ["2026-11-01T"]
NOW = T.parse_ts("2026-11-02T12:00:00Z")


def ts(sec):
    h, rem = divmod(int(sec), 3600)
    return "%s%02d:%02d:%02d.000Z" % (DAY[0], 10 + h, rem // 60, rem % 60)


def usage(read, write, out=5, inp=3, w1h=0):
    return {"input_tokens": inp, "cache_read_input_tokens": read, "cache_creation_input_tokens": write,
            "output_tokens": out, "cache_creation": {"ephemeral_5m_input_tokens": write - w1h,
                                                     "ephemeral_1h_input_tokens": w1h}}


class Run:
    """Builds one transcript: requests, assistant usage lines, tool calls."""

    def __init__(self, name, model="claude-opus-5-5", agent_type="general-purpose", qs=None):
        self.name, self.model, self.lines, self.n = name, model, [], 0
        self.qs = qs if qs is not None else "agent:builtin:" + agent_type
        self.prev_id, self.prev_count = None, 0

    def first(self, t_req, t_resp, startup, brief, u, params=None, cache_points=None, ttl=None):
        m0 = {"role": "user", "content": startup + [{"type": "text", "text": brief},
                                                    {"type": "text", "text": SR + "fake trailer"}]}
        h0, h1 = "h0-" + self.name, "h1-" + self.name
        self.lines += [
            {"type": "api-request-shape", "shapeHash": "shape-" + self.model, "shape": {"tools": []}},
            {"type": "api-request-blob", "hash": h0, "message": m0},
            {"type": "api-request-blob", "hash": h1, "message": LATER},
        ]
        return self._request(t_req, t_resp, u, tail=[h0, h1], keep=0, base=None, params=params,
                             cache_points=cache_points, ttl=ttl)

    def turn(self, t_req, t_resp, u, tools=(), model=None, keep=None, base="prev", shape=None, ttl=None):
        h = "t%d-%s" % (self.n, self.name)
        self.lines.append({"type": "api-request-blob", "hash": h, "message": {"role": "user", "content": "x"}})
        return self._request(t_req, t_resp, u, tail=[h], keep=self.prev_count if keep is None else keep,
                             base=self.prev_id if base == "prev" else base, tools=tools, model=model,
                             shape=shape, ttl=ttl)

    def _request(self, t_req, t_resp, u, tail, keep, base, params=None, tools=(), model=None, shape=None,
                 cache_points=None, ttl=None):
        self.n += 1
        rid = "req%d-%s" % (self.n, self.name)
        model = model or self.model
        cps = cache_points or [["system", 0], ["system", 1], ["messages", 1, "content", 0]]
        rec = {"type": "api-request", "id": rid, "timestamp": ts(t_req), "version": "9.9.9",
               "querySource": self.qs, "shapeHash": shape or ("shape-" + self.model),
               "params": dict({"model": model}, **(params or {})), "keep": keep, "tail": tail,
               "cacheControl": [{"path": p, "value": dict({"type": "ephemeral"}, **({"ttl": ttl} if ttl else {}))}
                                for p in cps]}
        if base:
            rec["base"] = base
        self.lines.append(rec)
        content = [{"type": "tool_use", "id": "tu%d-%d-%s" % (self.n, i, self.name), "name": name, "input": inp}
                   for i, (name, inp) in enumerate(tools)]
        asst = {"type": "assistant", "requestRef": rid, "timestamp": ts(t_resp), "version": "9.9.9",
                "message": {"id": "msg-" + rid, "model": model, "usage": u, "content": content,
                            "stop_reason": "tool_use" if tools else "end_turn"}}
        self.lines += [asst, dict(asst)]   # same message id twice: usage must count once
        for c in content:
            self.lines.append({"type": "user", "timestamp": ts(t_resp + 1), "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": c["id"], "content": "fake file body " * 50}]}})
        self.prev_count = keep + len(tail)
        self.prev_id = rid
        return self


class Fixture:
    def __init__(self, case):
        self.tmp = tempfile.TemporaryDirectory()
        case.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name

    def sub(self, project, session, run, agent_type="general-purpose", meta=True, raw_extra=()):
        d = os.path.join(self.root, project, session, "subagents")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "agent-%s.jsonl" % run.name), "w") as fh:
            for rec in run.lines:
                fh.write(json.dumps(rec) + "\n")
            for raw in raw_extra:
                fh.write(raw + "\n")
        if meta:
            with open(os.path.join(d, "agent-%s.meta.json" % run.name), "w") as fh:
                json.dump({"agentType": agent_type}, fh)

    def parent(self, project, session, run):
        d = os.path.join(self.root, project)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, session + ".jsonl"), "w") as fh:
            for rec in run.lines:
                fh.write(json.dumps(rec) + "\n")

    def report(self, since=None):
        since_ts = T.parse_ts(since + "T00:00:00Z") if since else None
        return T.build_report(self.root, since_ts, now=NOW)


def simple(name, t, startup=STARTUP_A, u=(0, 30000), **kw):
    return Run(name, **kw).first(t, t + 3, startup, "brief " + name, usage(*u))


def usage_only(run):
    run.lines = [rec for rec in run.lines if rec["type"] == "assistant"]
    return run


# --------------------------------------------------------------------------- helpers

class HelperTest(unittest.TestCase):
    def test_split_first_message(self):
        content = STARTUP_A + [{"type": "text", "text": "brief"}, {"type": "text", "text": SR + "x"}]
        startup, brief, rest = T.split_first_message(content)
        self.assertEqual((len(startup), brief["text"], len(rest)), (3, "brief", 1))
        self.assertEqual(T.split_first_message("just a brief"), ([], "just a brief", []))

    def test_parse_ts_fraction_digits(self):
        base = T.parse_ts("2026-11-01T10:00:00Z")
        self.assertAlmostEqual(T.parse_ts("2026-11-01T10:00:00.12Z"), base + 0.12, places=5)
        self.assertAlmostEqual(T.parse_ts("2026-11-01T10:00:00.1234567Z"), base + 0.123456, places=5)
        self.assertAlmostEqual(T.parse_ts("2026-11-01T12:00:00+02:00"), base, places=5)
        self.assertIsNone(T.parse_ts("not a time"))

    def test_model_names(self):
        self.assertEqual(T.normalise_model("claude-opus-5-5"), ("claude-opus-5-5", "claude-opus-5-5"))
        self.assertEqual(T.normalise_model("claude-opus-5-5-20261101"), ("claude-opus-5-5", "claude-opus-5-5"))
        self.assertEqual(T.normalise_model("us.anthropic.claude-sonnet-5-5-v1:0")[1], "claude-sonnet-5-5")
        self.assertEqual(T.normalise_model("claude-fable-5-20261101")[1], "claude-fable-5")
        self.assertEqual(T.normalise_model("arn:aws:bedrock:us-east-1:123456789012:inference-profile/x"),
                         ("other-model", None))
        self.assertEqual(T.normalise_model("claude-future-9"), ("other-model", None))
        self.assertEqual(T.normalise_model("claude-acme-internal-1"), ("other-model", None))
        self.assertEqual(T.normalise_model("claude-sonnet-5-1"), ("claude-sonnet-5-1", None))   # no nearest match
        self.assertEqual(T.normalise_model("claude-fable-5-3"), ("claude-fable-5-3", None))
        self.assertEqual(T.normalise_model("claude-opus-4-1@20250805")[1], "claude-opus-4-1")
        self.assertEqual(T.normalise_model("claude-sonnet-4-5[1m]")[1], "claude-sonnet-4-5")
        self.assertEqual(T.normalise_model("claude-haiku-4-5-20251001")[1], "claude-haiku-4-5")


# --------------------------------------------------------------------------- v1 start-up section

class StartupTest(unittest.TestCase):
    def test_sequential_siblings_are_warm_and_paired(self):
        fx = Fixture(self)
        fx.sub("projA", "sess1", simple("a1", 0))
        fx.sub("projA", "sess1", simple("a2", 60, u=(18000, 21000)))
        r = fx.report()
        self.assertEqual(r["spawns"]["count"], 2)
        self.assertEqual(r["first_request"]["all"]["cache_write"]["sum"], 51000)  # dup ids counted once
        w = r["warm_predecessor"]["by_evidence"]["request-body"]
        self.assertEqual(w["same_session_5m"]["spawns"], 1)
        self.assertEqual(r["controlled_pairs"]["count"], 1)
        cons = r["avoidable_startup_writes"]["conservative"]
        self.assertEqual(cons["spawns"], 1)
        self.assertTrue(0 < cons["tokens"] < 21003)
        self.assertGreater(cons["usd"], 0)
        self.assertEqual(list(r["spawns"]["projects"]), ["project-1"])

    def test_parallel_siblings_are_not_warm(self):
        fx = Fixture(self)
        fx.sub("projA", "sess1", Run("p1").first(0, 4, STARTUP_A, "b1", usage(0, 30000)))
        fx.sub("projA", "sess1", Run("p2").first(1, 5, STARTUP_A, "b2", usage(0, 30000)))
        w = fx.report()["warm_predecessor"]["by_evidence"]["request-body"]
        self.assertEqual(w["same_session_5m"]["spawns"], 0)
        self.assertEqual(w["parallel_only_5m"]["spawns"], 1)
        self.assertEqual(w["parallel_only_5m_with_zero_read"], 1)

    def test_prefix_mismatches(self):
        fx = Fixture(self)
        fx.sub("projA", "sess1", simple("d1", 0))
        fx.sub("projA", "sess1", simple("d2", 60, startup=STARTUP_B, u=(18000, 21000)))
        fx.sub("projA", "sess2", Run("d3").first(0, 3, STARTUP_A, "b", usage(0, 30000), params={"thinking": 1}))
        fx.sub("projA", "sess2", Run("d4").first(60, 63, STARTUP_A, "b", usage(18000, 21000),
                                                 params={"thinking": 2}))
        w = fx.report()["warm_predecessor"]["by_evidence"]["request-body"]
        self.assertEqual(w["same_project_1h"]["spawns"], 0)

    def test_window_and_scope(self):
        fx = Fixture(self)
        fx.sub("projA", "sess1", simple("w1", 0))
        fx.sub("projA", "sess2", simple("w2", 1800))
        w = fx.report()["warm_predecessor"]["by_evidence"]["request-body"]
        self.assertEqual(w["same_session_1h"]["spawns"], 0)
        self.assertEqual(w["same_project_5m"]["spawns"], 0)
        self.assertEqual(w["same_project_1h"]["spawns"], 1)

    def test_wider_scenario_reports_net(self):
        fx = Fixture(self)
        fx.sub("projA", "sess1", simple("x1", 0))
        fx.sub("projA", "sess1", simple("x2", 1000, u=(18000, 21000)))
        wider = fx.report()["avoidable_startup_writes"]["wider_scenario"]
        self.assertIn("net_usd", wider)
        self.assertLess(wider["net_usd"], wider["usd"])

    def test_startup_already_cached_is_excluded(self):
        fx = Fixture(self)
        fx.sub("projA", "sess1", simple("c0", 0, u=(18000, 21000)))  # sets the tools+system reference
        cps = [["system", 0], ["system", 1], ["messages", 0, "content", 2], ["messages", 1, "content", 0]]
        fx.sub("projA", "sess1", Run("c1").first(100, 103, STARTUP_A, "b", usage(23000, 16000), cache_points=cps))
        r = fx.report()
        self.assertEqual(r["spawns"]["first_requests_with_breakpoint_before_brief"], 1)
        self.assertGreaterEqual(r["first_message_layout"]["first_requests_reading_startup_from_cache"], 1)
        self.assertEqual(r["avoidable_startup_writes"]["conservative"]["already_cached"], 1)

    def test_usage_only_is_weaker_and_not_mixed(self):
        fx = Fixture(self)
        fx.sub("projA", "sess1", usage_only(Run("u1").first(0, 3, STARTUP_A, "b", usage(0, 30000))))
        fx.sub("projA", "sess1", simple("u2", 60, u=(18000, 21000)))
        by = fx.report()["warm_predecessor"]["by_evidence"]
        self.assertEqual(by["request-body"]["same_session_5m"]["spawns"], 0)   # no cross-evidence pairing
        self.assertIn("WEAKER", by["usage-only"]["evidence_used"])

    def test_no_estimate_prints_na(self):
        fx = Fixture(self)
        for name, t in (("n1", 0), ("n2", 60)):
            fx.sub("projA", "sess1", usage_only(Run(name).first(t, t + 3, STARTUP_A, "b", usage(0, 30000))))
        r = fx.report()
        self.assertEqual(r["avoidable_startup_writes"]["conservative"]["tokens"], "n/a")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            T.print_text(r)
        self.assertIn("n/a tokens", out.getvalue())

    def test_since_keeps_earlier_predecessors(self):
        fx = Fixture(self)
        DAY[0] = "2026-10-31T"
        try:
            fx.sub("projA", "sess1", Run("s0").first(13 * 3600 + 3500, 13 * 3600 + 3503, STARTUP_A, "b",
                                                     usage(0, 30000)))
        finally:
            DAY[0] = "2026-11-01T"
        fx.sub("projA", "sess1", Run("s1").first(-10 * 3600 + 100, -10 * 3600 + 103, STARTUP_A, "b",
                                                 usage(18000, 21000)))
        r = fx.report(since="2026-11-01")
        self.assertEqual(r["spawns"]["count"], 1)
        self.assertEqual(r["warm_predecessor"]["by_evidence"]["request-body"]["same_session_5m"]["spawns"], 1)

    def test_degrades_on_bad_input(self):
        fx = Fixture(self)
        run = simple("m1", 0)
        run.lines.insert(0, {"type": "some-future-record"})
        fx.sub("projA", "sess1", run, meta=False, raw_extra=["{not json", "[1, 2]", ""])
        fx.sub("projA", "sess1", Run("empty"), meta=False)
        bad = simple("bad1", 10)
        for rec in bad.lines:
            if rec["type"] == "api-request":
                rec["cacheControl"] = None
                rec["tail"] = [{"not": "a hash"}]
        fx.sub("projA", "sess1", bad)
        r = fx.report()
        self.assertEqual(r["sources"]["malformed_lines"], 2)
        self.assertEqual(r["sources"]["spawns_without_usage"], 1)
        self.assertEqual(r["unfamiliar_record_count"], 1)
        self.assertEqual(r["spawns"]["count"], 2)
        self.assertEqual(r["sources"]["first_request_body_incomplete"], 1)
        self.assertIn("general-purpose", r["first_request"]["by_agent_type"])

    def test_no_subagent_files_note(self):
        fx = Fixture(self)
        fx.parent("projA", "sess1", Run("main", qs="repl_main_thread").first(0, 3, STARTUP_A, "b", usage(0, 9)))
        self.assertIn("Older Claude Code versions", fx.report()["note"])


# --------------------------------------------------------------------------- v2 spend sections

class SpendTest(unittest.TestCase):
    def build(self):
        fx = Fixture(self)
        # Parent reads a file before spawning.
        parent = Run("main", qs="repl_main_thread").first(0, 2, STARTUP_A, "b", usage(0, 10000, out=100))
        parent.turn(5, 7, usage(10000, 500, out=50), tools=[("Read", {"file_path": SECRET_PATH})])
        fx.parent("projA", "sess1", parent)
        # s1 reads the same file, grows, hands back, is resumed 10 min later (TTL miss).
        s1 = Run("s1").first(20, 22, STARTUP_A, "brief one", usage(0, 30000, out=50))
        s1.turn(25, 27, usage(30000, 2000, out=40), tools=[("Read", {"file_path": SECRET_PATH})])
        s1.turn(30, 32, usage(32000, 1000, out=40))
        s1.turn(35, 37, usage(33000, 500, out=300), tools=[("SubagentHandback", {"message": "fake report " * 30})])
        s1.turn(635, 640, usage(0, 34000, out=20), tools=[("Bash", {"command": "true"})])
        s1.turn(650, 652, usage(34000, 200, out=200), tools=[("SubagentHandback", {"message": "done"})])
        fx.sub("projA", "sess1", s1)
        # s2: sibling reads the same file; a model switch mid-run causes a miss.
        s2 = Run("s2").first(40, 42, STARTUP_A, "brief two", usage(18000, 20000))
        s2.turn(45, 47, usage(38000, 1000), tools=[("Read", {"file_path": SECRET_PATH})])
        s2.turn(50, 52, usage(0, 39500), model="claude-sonnet-5-5")
        s2.turn(55, 57, usage(39500, 100), model="claude-sonnet-5-5",
                tools=[("SubagentHandback", {"message": "short"})])
        fx.sub("projA", "sess1", s2)
        # s3: stopped mid-task long ago, no report.
        s3 = Run("s3").first(60, 62, STARTUP_A, "brief three", usage(0, 30000))
        s3.turn(70, 72, usage(30000, 100), tools=[("Bash", {"command": "sleep"})])
        fx.sub("projA", "sess1", s3)
        # s4: dated model ID (priced via normalisation); s5: ARN model + custom agent type (hidden, unpriced).
        fx.sub("projA", "sess2", Run("s4", model="claude-opus-5-5-20261101").first(
            0, 2, STARTUP_A, "b", usage(0, 1000)))
        fx.sub("projA", "sess2", Run("s5", model="arn:aws:bedrock:us-east-1:123456789012:x", qs="agent:custom").first(
            0, 2, STARTUP_A, "b", usage(0, 1000)), agent_type="acme-secret-reviewer")
        return fx, fx.report()

    def test_bill(self):
        _, r = self.build()
        b = r["spend"]["bill"]
        self.assertEqual(b["subagents"]["by_phase"]["first request"]["requests"], 5)
        self.assertEqual(b["subagents"]["by_phase"]["later turns"]["requests"], 9)
        opus = b["subagents"]["by_model"]["claude-opus-5-5"]
        self.assertEqual(opus["tokens"]["read"], 30000 + 32000 + 33000 + 34000 + 18000 + 38000 + 30000)
        self.assertAlmostEqual(opus["usd"]["read"], round(opus["tokens"]["read"] * 0.20 / 1e6, 2))
        self.assertIn("other-model", b["subagents"]["unpriced_tokens"])
        self.assertGreater(b["parents"]["usd_total"], 0)
        self.assertTrue(0 < b["subagent_share_of_usd_pct"] < 100)

    def test_context_growth(self):
        _, r = self.build()
        g = r["spend"]["context_growth"]
        self.assertEqual(g["turns_per_spawn"]["n"], 5)
        self.assertIn("1-5", g["cost_by_turn_count"])
        self.assertGreater(g["rereading_usd"]["later_turn_cache_reads_total"], 0)
        self.assertIn("not waste", g["label"])

    def test_mid_run_misses(self):
        _, r = self.build()
        sub = r["spend"]["mid_run_misses"]["subagents"]
        self.assertEqual(sub["by_cause"][T.RESUME_GT]["count"], 1)
        self.assertEqual(sub["by_cause"][T.RESUME_GT]["rewritten_tokens"], 33503)
        self.assertEqual(sub["by_cause"]["model changed"]["count"], 1)
        self.assertEqual(sub["options"]["resume_within_5_min"]["resumes_after_ttl"], 1)
        self.assertIn("net_usd", sub["options"]["one_hour_ttl_for_all_subagent_writes"])
        self.assertLess(sub["options"]["one_hour_ttl_on_finishing_request_only"]["net_usd"], 0)

    def test_compaction_and_gap(self):
        fx = Fixture(self)
        s = Run("g1").first(0, 2, STARTUP_A, "b", usage(0, 30000), )
        s.lines[-2]["message"]["stop_reason"] = s.lines[-1]["message"]["stop_reason"] = "tool_use"
        s.turn(1000, 1002, usage(0, 30100), tools=[("Bash", {"command": "long"})])  # long tool run
        s.lines.append({"type": "system", "subtype": "compact_boundary", "timestamp": ts(1010)})
        s.turn(1020, 1022, usage(0, 5000), keep=0, base=None)     # compaction
        fx.sub("projA", "sess1", s)
        causes = fx.report()["spend"]["mid_run_misses"]["subagents"]["by_cause"]
        self.assertEqual(causes["gap > TTL"]["count"], 1)
        self.assertEqual(causes["compaction"]["count"], 1)

    def test_hand_back(self):
        _, r = self.build()
        h = r["spend"]["hand_back"]
        self.assertEqual(h["spawns_with_report"], 2)
        self.assertGreater(h["spawn_tokens_per_report_token"]["median"], 1)

    def test_duplicate_reads(self):
        _, r = self.build()
        d = r["spend"]["duplicate_reads"]
        self.assertEqual(d["already_read_by_parent_before_spawn"]["reads"], 2)
        self.assertEqual(d["already_read_by_an_earlier_sibling"]["reads"], 1)
        self.assertGreater(d["already_read_by_an_earlier_sibling"]["tokens"], 0)

    def test_endings(self):
        _, r = self.build()
        e = r["spend"]["endings"]["by_kind"]
        self.assertEqual(e["hand-back"]["spawns"], 2)
        # s3 plus the two one-request spawns s4/s5 end without any report.
        self.assertEqual(e["no report: stopped mid-task"]["spawns"], 3)
        self.assertGreater(e["no report: stopped mid-task"]["usd"], 0)

    def test_resume_after_final_text_reply(self):
        fx = Fixture(self)
        s = Run("r1").first(0, 2, STARTUP_A, "b", usage(0, 30000))     # ends with end_turn, no hand-back tool
        s.turn(700, 702, usage(0, 30500))
        fx.sub("projA", "sess1", s)
        causes = fx.report()["spend"]["mid_run_misses"]["subagents"]["by_cause"]
        self.assertEqual(causes[T.RESUME_GT]["count"], 1)

    def test_one_hour_option_does_not_double_count(self):
        fx = Fixture(self)
        s = Run("o1").first(0, 2, STARTUP_A, "b", usage(0, 30000))
        s.turn(700, 702, usage(0, 30000))
        fx.sub("projA", "sess1", s)
        o = fx.report()["spend"]["mid_run_misses"]["subagents"]["options"]["one_hour_ttl_for_all_subagent_writes"]
        # Only the first request's 30,000 written tokens carry the 1h premium ($3/MTok for Opus 5.5);
        # the 30,000 re-written ones become reads.
        self.assertAlmostEqual(o["usd_extra_1h_premium_on_remaining_writes"], 0.09, places=2)

    def test_duplicate_read_ranges_and_order(self):
        fx = Fixture(self)
        a = Run("a").first(0, 2, STARTUP_A, "b", usage(0, 1000))
        a.turn(100, 102, usage(1000, 100), tools=[("Read", {"file_path": SECRET_PATH, "offset": 1, "limit": 50})])
        b = Run("b").first(10, 12, STARTUP_A, "b", usage(0, 1000))     # spawned after a, reads earlier
        b.turn(20, 22, usage(1000, 100), tools=[("Read", {"file_path": SECRET_PATH, "offset": 1, "limit": 50})])
        c = Run("c").first(30, 32, STARTUP_A, "b", usage(0, 1000))
        c.turn(200, 202, usage(1000, 100), tools=[("Read", {"file_path": SECRET_PATH, "offset": 500, "limit": 10})])
        for run in (a, b, c):
            fx.sub("projA", "sess1", run)
        sib = fx.report()["spend"]["duplicate_reads"]["already_read_by_an_earlier_sibling"]
        self.assertEqual(sib["reads"], 1)          # a's read (t=100) duplicates b's earlier read (t=20)
        self.assertEqual(sib["partial"], 1)
        self.assertEqual(sib["same_file_other_range_not_counted"], 1)   # c reads another range

    def test_bill_sources_and_unmatched_requests(self):
        fx = Fixture(self)
        main = Run("m", qs="repl_main_thread").first(0, 2, STARTUP_A, "b", usage(0, 1000))
        main.lines.append({"type": "api-request", "id": "lost", "timestamp": ts(5), "querySource": "repl_main_thread"})
        fx.parent("projA", "sess1", main)
        fx.parent("projA", "sess2", Run("k", qs="sdk").first(0, 2, STARTUP_A, "b", usage(0, 1000)))
        fx.sub("projA", "sess1", simple("x", 10))
        pb = fx.report()["spend"]["bill"]["parents"]
        self.assertEqual(pb["requests_without_response"], 1)
        self.assertEqual(pb["by_request_source"]["Agent SDK"]["requests"], 1)
        self.assertEqual(pb["by_request_source"]["main thread"]["requests"], 1)

    def test_privacy_routes(self):
        fx = Fixture(self)
        sp = Run("q1", qs="agent:builtin:acme-secret-team").first(0, 2, STARTUP_A, "b", usage(0, 1000))
        sp.lines.append({"type": "acme-secret-record-type"})
        fx.sub("projA", "sess1", sp, agent_type="acme-secret-team")
        main = Run("m", qs="repl_main_thread").first(0, 2, STARTUP_A, "b", usage(0, 1000))
        main.lines.append({"type": "user", "message": {"role": "user", "content":
                           "<task-notification><task-id>q1</task-id><status>acmesecretstatus</status>"}})
        fx.parent("projA", "sess1", main)
        r = fx.report()
        self.assertIn("custom-1", r["first_request"]["by_agent_type"])
        self.assertEqual(r["unfamiliar_record_count"], 1)
        for extra in ([], ["--json"]):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                T.main(["--projects-dir", fx.root] + extra)
            out = buf.getvalue()
            for secret in ("acme-secret-team", "acme-secret-record-type", "acmesecretstatus"):
                self.assertNotIn(secret, out, secret)
            self.assertIn("other", out)

    def test_agent_types_and_models_are_sanitised(self):
        _, r = self.build()
        self.assertIn("custom-1", r["first_request"]["by_agent_type"])
        self.assertIn("other-model", r["first_request"]["by_model"])
        self.assertIn("claude-opus-5-5", r["first_request"]["by_model"])

    def test_output_privacy(self):
        fx, _ = self.build()
        for extra in ([], ["--json"], ["--share"]):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(T.main(["--projects-dir", fx.root] + extra), 0)
            out = buf.getvalue()
            for secret in ("brief one", "fake report", "fake file body", "fake claude md", SECRET_PATH,
                           "secret-project", "projA", "sess1", fx.root, "acme-secret-reviewer",
                           "123456789012", "arn:aws", "agent:custom"):
                self.assertNotIn(secret, out, secret)


# --------------------------------------------------------------------------- share block

def run_main(*args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = T.main(list(args))
    return code, buf.getvalue()


class ShareBlockTest(unittest.TestCase):
    def check_form(self, block):
        lines = block.splitlines()
        self.assertTrue(9 <= len(lines) <= 14, block)
        self.assertIn(T.REPO_URL, block)
        self.assertIn("API list prices", block)
        for line in lines:
            self.assertLessEqual(line.count("$"), 1, line)   # a '$' pair can render as math on GitHub
        return lines

    def test_figures_match_the_report(self):
        fx, r = SpendTest.build(self)
        block = r["share_block"]
        self.check_form(block)
        b, sp = r["spend"]["bill"], r["spend"]
        sm = r["summary"]
        self.assertIn("Recorded usage: $%.2f over 1 parent session and 5 subagent spawns, 2026-11-01 to "
                      "2026-11-01 (priced models only)" % sm["total"]["usd"], block)
        self.assertIn("Split: parent sessions %s%%, subagents %s%%" % (
            sm["split"]["parent_sessions"]["pct"], sm["split"]["subagents"]["pct"]), block)
        self.assertAlmostEqual(sm["split"]["subagents"]["pct"], b["subagent_share_of_usd_pct"], places=1)
        lr = sp["context_growth"]["spawns_over_50_turns"]
        self.assertIn("subagent spawns over 50 turns: %s%% of subagent spend" % lr["share_of_subagent_usd_pct"], block)
        v = sp["mid_run_misses"]["subagents"]["options"]["resume_within_5_min"]
        self.assertIn("cache expired: 1, $%.2f avoidable by resuming sooner" % v["usd_avoidable"], block)
        self.assertIn("Median subagent start-up context: %s bytes"
                      % f"{r['first_message_layout']['startup_bytes']['median']:,}", block)
        # The same block in all three outputs.
        _, text = run_main("--projects-dir", fx.root)
        self.assertIn(T.SHARE_HEADING + "\n" + "=" * 72 + "\n", text)
        _, share = run_main("--projects-dir", fx.root, "--share")
        self.assertEqual(share.strip(), text.split("=" * 72 + "\n")[-1].strip())
        _, js = run_main("--projects-dir", fx.root, "--json")
        self.assertEqual(json.loads(js)["share_block"], share.strip())

    def test_startup_line_with_a_warm_predecessor(self):
        fx = Fixture(self)
        fx.sub("projA", "sess1", simple("a1", 0))
        fx.sub("projA", "sess1", simple("a2", 60, u=(18000, 21000)))
        r = fx.report()
        cons = r["avoidable_startup_writes"]["conservative"]
        self.assertIn("cache breakpoint (anthropics/claude-code#112089): $%.2f over 1 spawns" % cons["usd"],
                      r["share_block"])
        self.assertIn("Longest tenth of parent sessions: n/a (no priced parent sessions)", r["share_block"])
        self.assertEqual(r["share_block"].count("n/a"), 1)

    def test_no_spawns_is_na_not_zero(self):
        fx = Fixture(self)
        fx.parent("projA", "sess1", Run("main", qs="repl_main_thread").first(0, 3, STARTUP_A, "b", usage(0, 9)))
        block = fx.report()["share_block"]
        self.check_form(block)
        self.assertIn("Recorded usage: n/a (recorded spend rounds to zero)", block)
        self.assertIn("Subagents resumed after their 5-min cache expired: n/a (no spawns)", block)
        self.assertIn("#112089): n/a (no spawns)", block)
        self.assertIn("Median subagent start-up context: n/a (no spawns)", block)
        self.assertNotIn("$0", block)

    def test_no_request_bodies(self):
        fx = Fixture(self)
        for name, t in (("n1", 0), ("n2", 60)):
            fx.sub("projA", "sess1", usage_only(Run(name).first(t, t + 3, STARTUP_A, "b", usage(0, 30000))))
        block = fx.report()["share_block"]
        self.check_form(block)
        self.assertIn("Recorded usage: $", block)
        self.assertIn("#112089): n/a (no request bodies recorded)", block)
        self.assertIn("Median subagent start-up context: n/a (no request bodies recorded)", block)

    def test_unpriced_models(self):
        fx = Fixture(self)
        fx.sub("projA", "sess1", simple("u1", 0, model="claude-sonnet-5-1"))       # not in the price table
        fx.sub("projA", "sess1", simple("u2", 60, u=(18000, 21000), model="claude-sonnet-5-1"))
        r = fx.report()
        self.assertEqual(r["spend"]["bill"]["subagents"]["usd_total"], 0)
        block = r["share_block"]
        self.check_form(block)
        self.assertIn("Recorded usage: n/a (models not in the price table)", block)
        self.assertIn("Subagents resumed after their 5-min cache expired: n/a (subagent models not in the price "
                      "table)", block)
        self.assertIn("mid-session): n/a (models not in the price table)", block)
        self.assertIn("#112089): n/a (models not in the price table)", block)
        self.assertNotIn("$0", block)

    def test_no_qualifying_spawn(self):
        fx = Fixture(self)
        fx.sub("projA", "sess1", Run("p1").first(0, 4, STARTUP_A, "b1", usage(0, 30000)))
        fx.sub("projA", "sess1", Run("p2").first(1, 5, STARTUP_A, "b2", usage(0, 30000)))   # parallel
        block = fx.report()["share_block"]
        self.assertIn("#112089): n/a (no spawn followed an identical finished one", block)
        self.assertNotIn("$0.00 over", block)

    def test_share_and_json_are_exclusive(self):
        fx = Fixture(self)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            T.main(["--projects-dir", fx.root, "--share", "--json"])


# --------------------------------------------------------------------------- whole-machine view

MCP_SECRET = "mcp__acme_secret_server__lookup_customer"
CUSTOM_SECRET = "AcmeSecretInternalTool"
ATTACH_SECRET = "acme secret attachment body"
PROMPT_SECRET = "acme secret prompt text"


def main_run(name="main", qs="repl_main_thread"):
    return Run(name, qs=qs)


class WholeMachineTest(unittest.TestCase):
    def build(self):
        fx = Fixture(self)
        # Session 1: grows, then the user returns 3 h later (1-hour TTL expired).
        m = main_run().first(0, 2, STARTUP_A, "b", usage(0, 20000, w1h=20000), ttl="1h")
        m.turn(10, 12, usage(20000, 30000, w1h=30000), ttl="1h")
        m.turn(3 * 3600, 3 * 3600 + 2, usage(0, 50100, w1h=50100), ttl="1h")
        fx.parent("projA", "sess1", m)
        # Session 2: a 5-min write then, 6 s later, a 1-hour request that misses (TTL switch);
        # then a tools/system change and a model switch while the cache is warm.
        t = main_run("t").first(0, 2, STARTUP_A, "b", usage(0, 40000, w1h=40000), ttl="1h")
        t.turn(100, 102, usage(0, 40100), ttl=None)                    # TTL switch 1 h -> 5 min
        t.turn(108, 110, usage(0, 40200, w1h=40200), ttl="1h")         # TTL switch 5 min -> 1 h
        t.turn(120, 122, usage(0, 40300, w1h=40300), ttl="1h", shape="shape-other")      # tools changed
        t.turn(130, 132, usage(0, 40400, w1h=40400), ttl="1h", shape="shape-other",
               model="claude-sonnet-5-5")                                               # model changed
        fx.parent("projA", "sess2", t)
        fx.sub("projA", "sess1", simple("s1", 20))
        return fx, fx.report()

    def test_items_add_up_and_are_labelled(self):
        _, r = self.build()
        s = r["summary"]
        self.assertAlmostEqual(sum(d["usd"] for d in s["items"]), s["total"]["usd"], delta=0.05)
        self.assertEqual([d["rank"] for d in s["items"]], list(range(1, len(s["items"]) + 1)))
        self.assertEqual(sorted(d["usd"] for d in s["items"])[::-1], [d["usd"] for d in s["items"]])
        for d in s["items"]:
            self.assertIn(d["kind"], ("ordinary work", "avoidable"))
            self.assertTrue(d["measure"].startswith(("measured", "estimated")))
            if d["kind"] == "avoidable":
                self.assertTrue(d["avoided_by"] and d["assumption"])
        keys = {d["key"] for d in s["items"]}
        self.assertTrue({"reads", "output", "writes", "returned_after_expiry", "ttl_switch", "tools_changed",
                         "model_changed"} <= keys, keys)
        self.assertEqual(s["total"]["parent_sessions"], 2)
        self.assertEqual(s["total"]["subagent_spawns"], 1)

    def test_returned_after_expiry_fresh_session_comparison(self):
        _, r = self.build()
        d = next(x for x in r["summary"]["items"] if x["key"] == "returned_after_expiry")
        self.assertEqual(d["count"], 1)
        self.assertEqual(d["tokens"], 50003)
        # Continuing re-wrote 50,003 tokens at the 1h price ($8/MTok); a fresh session would have
        # started at this session's first prompt (20,003), so at most 30,000 tokens were avoidable.
        self.assertAlmostEqual(d["usd"], 0.40, places=2)
        self.assertAlmostEqual(d["avoidable_usd"], 0.24, places=2)
        self.assertAlmostEqual(d["usd_if_cache_had_been_warm"], 0.39, places=2)
        g = r["parents"]["returns_after_cache_expired_by_gap"]
        self.assertEqual(g["by_gap"]["2-8 h"]["misses"], 1)

    def test_ttl_switch_cause(self):
        _, r = self.build()
        causes = r["spend"]["mid_run_misses"]["parents"]["by_cause"]
        # Only 5 min -> 1 h is the documented 'Mixing different TTLs' case; 1 h -> 5 min stays unexplained.
        self.assertEqual(causes[T.TTL_SWITCH]["count"], 1)
        self.assertEqual(causes["unexplained"]["count"], 1)
        self.assertEqual(causes["tools/system changed"]["count"], 1)
        self.assertEqual(causes["model changed"]["count"], 1)
        d = next(x for x in r["summary"]["items"] if x["key"] == "ttl_switch")
        self.assertIn("Mixing different TTLs", d["how_it_arises"])
        self.assertNotIn("or the reverse", d["how_it_arises"])
        self.assertEqual(d["claude_code_versions"], "9.9.9 to 9.9.9")
        self.assertEqual(d["followed_a_return_after_expiry_or_compaction"], 0)
        m = r["summary"]["mid_session_changes"]
        self.assertEqual(m["count"], 3)

    def test_gap_buckets_all_listed(self):
        _, r = self.build()
        g = r["parents"]["returns_after_cache_expired_by_gap"]
        self.assertEqual(list(g["by_gap"]), [label for _, _, label in T.GAP_HOUR_BUCKETS])
        self.assertEqual(g["of_which_compaction_in_the_gap"]["count"], 0)

    def test_parent_depth(self):
        _, r = self.build()
        pa = r["parents"]
        self.assertEqual(pa["sessions"], 2)
        self.assertEqual(sum(v["sessions"] for v in pa["cost_by_turn_count"].values()), 2)
        self.assertEqual(pa["longest_tenth_of_sessions"]["sessions"], 1)
        self.assertIn("1", pa["cache_read_per_turn_by_turn_index"])
        self.assertGreater(pa["one_hour_cache_ttl"]["usd_1h_write_premium_paid"], 0)

    def test_text_output_leads_with_the_summary(self):
        fx, _ = self.build()
        _, text = run_main("--projects-dir", fx.root)
        self.assertTrue(text.startswith("What is eating your Claude Code usage"))
        self.assertLess(text.index("Ranked by size"), text.index("A. Parent sessions"))
        self.assertLess(text.index("C. Subagents"), text.index("D. Subagent start-up context"))
        self.assertIn("Usage allowance", text)


class ContextFillTest(unittest.TestCase):
    def build(self):
        fx = Fixture(self)
        m = main_run().first(0, 2, STARTUP_A, "b", usage(0, 20000, out=100))
        m.turn(10, 12, usage(20000, 1000, out=200),
               tools=[("Read", {"file_path": SECRET_PATH}), (MCP_SECRET, {"q": "x"}), (CUSTOM_SECRET, {})])
        m.lines.append({"type": "attachment", "uuid": "a1", "timestamp": ts(15),
                        "attachment": {"type": "acme-secret-kind"},
                        "rendered": [{"type": "text", "text": ATTACH_SECRET * 20}]})
        m.lines.append({"type": "user", "uuid": "u1", "timestamp": ts(16),
                        "message": {"role": "user", "content": PROMPT_SECRET * 10}})
        m.turn(20, 22, usage(21000, 1500, out=10))
        fx.parent("projA", "sess1", m)
        return fx, fx.report()

    def test_sources_and_names(self):
        _, r = self.build()
        cf = r["context_fill"]
        names = [x["source"] for x in cf["sources"]]
        self.assertIn(T.FILL_START, names)
        self.assertIn(T.FILL_OUTPUT, names)
        self.assertIn("tool results: Read", names)
        self.assertIn("tool results: mcp-tool-1", names)
        self.assertIn("tool results: other-tool-1", names)
        self.assertIn("attachments", names)
        self.assertIn("your prompts", names)
        self.assertAlmostEqual(sum(x["share_of_input_pct"] for x in cf["sources"]), 100, delta=0.5)
        # Every request's prompt is split, so the covered tokens equal the sum of prompts.
        self.assertEqual(cf["prompt_tokens_covered"], 20003 + 21003 + 22503)
        self.assertIsNotNone(cf["check_attributed_over_measured_growth"])

    def test_compaction_restarts_the_split(self):
        fx = Fixture(self)
        m = main_run().first(0, 2, STARTUP_A, "b", usage(0, 20000))
        m.turn(10, 12, usage(20000, 5000))
        m.lines.append({"type": "system", "subtype": "compact_boundary", "timestamp": ts(15)})
        m.turn(20, 22, usage(0, 6000), keep=0, base=None)
        fx.parent("projA", "sess1", m)
        names = [x["source"] for x in fx.report()["context_fill"]["sources"]]
        self.assertIn(T.FILL_AFTER, names)

    def test_privacy_of_new_sections(self):
        fx, _ = self.build()
        for extra in ([], ["--json"], ["--share"]):
            _, out = run_main("--projects-dir", fx.root, *extra)
            for secret in (MCP_SECRET, "acme_secret_server", CUSTOM_SECRET, ATTACH_SECRET, PROMPT_SECRET,
                           "acme-secret-kind", "fake file body", SECRET_PATH, "projA", "sess1", fx.root):
                self.assertNotIn(secret, out, (secret, extra))


class TtlDependenceTest(unittest.TestCase):
    """Machines whose main thread uses the 5-minute TTL, versions without request records, idle compaction."""

    def test_five_minute_main_thread(self):
        fx = Fixture(self)
        m = main_run().first(0, 2, STARTUP_A, "b", usage(0, 20000))
        m.turn(10, 12, usage(20000, 30000))
        m.turn(10 + 20 * 60, 12 + 20 * 60, usage(0, 50100))          # 20-minute gap: past a 5-min TTL
        fx.parent("projA", "sess1", m)
        r = fx.report()
        g = r["parents"]["returns_after_cache_expired_by_gap"]
        self.assertEqual(g["count"], 1)
        self.assertEqual(g["by_gap"]["15-60 min"]["misses"], 1)
        self.assertEqual(len(g["by_gap"]), len(T.GAP_HOUR_BUCKETS))
        o = r["parents"]["one_hour_cache_ttl"]
        self.assertTrue(str(o["net_usd"]).startswith("n/a"))
        self.assertTrue(str(o["usd_1h_write_premium_paid"]).startswith("n/a"))
        d = next(x for x in r["summary"]["items"] if x["key"] == "returned_after_expiry")
        self.assertIn("5 min on 3 parent requests", d["how_it_arises"])
        self.assertNotIn("1 h", d["how_it_arises"])
        _, text = run_main("--projects-dir", fx.root)
        for phrase in ("gaps of hours", "on a subscription) writes", "no habit"):
            self.assertNotIn(phrase, text)
        self.assertIn("n/a (no 1-hour cache writes", text)
        self.assertIn("median gap 20 min", text)

    def test_no_request_records_means_cause_unknown(self):
        fx = Fixture(self)
        m = main_run().first(0, 2, STARTUP_A, "b", usage(0, 20000, w1h=20000), ttl="1h")
        m.turn(10, 12, usage(20000, 30000, w1h=30000), ttl="1h")
        m.turn(3 * 3600, 3 * 3600 + 2, usage(0, 50100, w1h=50100), ttl="1h")
        fx.parent("projA", "sess1", usage_only(m))
        r = fx.report()
        causes = r["spend"]["mid_run_misses"]["parents"]["by_cause"]
        self.assertEqual(list(causes), [T.TTL_UNKNOWN])
        keys = {d["key"] for d in r["summary"]["items"]}
        self.assertIn("ttl_unknown", keys)
        self.assertNotIn("returned_after_expiry", keys)
        self.assertNotIn("ttl_switch", keys)
        self.assertEqual(r["parents"]["returns_after_cache_expired_by_gap"]["count"], 0)

    def test_idle_compaction_return(self):
        fx = Fixture(self)
        m = main_run().first(0, 2, STARTUP_A, "b", usage(0, 20000, w1h=20000), ttl="1h")
        m.turn(10, 12, usage(20000, 60000, w1h=60000), ttl="1h")
        m.lines.append({"type": "system", "subtype": "compact_boundary", "timestamp": ts(10 + 55 * 60)})
        m.turn(3 * 3600, 3 * 3600 + 2, usage(0, 25000, w1h=25000), ttl="1h", keep=0, base=None)
        fx.parent("projA", "sess1", m)
        r = fx.report()
        c = r["parents"]["returns_after_cache_expired_by_gap"]["of_which_compaction_in_the_gap"]
        self.assertEqual(c["count"], 1)
        self.assertEqual(c["compaction_minutes_after_previous_request"]["median"], 55.0)
        d = next(x for x in r["summary"]["items"] if x["key"] == "returned_after_expiry")
        self.assertEqual(d["of_which_compaction_in_gap"]["count"], 1)
        # A warm cache would not have avoided a return after compaction.
        self.assertEqual(d["usd_if_cache_had_been_warm"], 0)
        _, text = run_main("--projects-dir", fx.root)
        self.assertIn("compaction summary requests are not recorded", text)
        _, share = run_main("--projects-dir", fx.root, "--share")
        self.assertIn("on the returning requests alone", share)
        self.assertIn("later re-reads not counted", share)
        for out in (text, share):
            self.assertNotIn(fx.root, out)
            self.assertNotIn("projA", out)

    def test_fresh_session_saving_subtracts_what_is_still_cached(self):
        fx = Fixture(self)
        m = main_run().first(0, 2, STARTUP_A, "b", usage(0, 20000, w1h=20000), ttl="1h")
        m.turn(10, 12, usage(20000, 60000, w1h=60000), ttl="1h")
        m.turn(3 * 3600, 3 * 3600 + 2, usage(15000, 65100, w1h=65100), ttl="1h")
        fx.parent("projA", "sess1", m)
        d = next(x for x in fx.report()["summary"]["items"] if x["key"] == "returned_after_expiry")
        # Re-written 80,003 - 15,000 = 65,003; a fresh start writes 20,003 - 15,000 = 5,003; saving 60,000 x $8/MTok.
        self.assertEqual(d["tokens"], 65003)
        self.assertAlmostEqual(d["avoidable_usd"], 0.48, places=2)
        self.assertEqual(d["read_at_return_median"], 15000)


class SecondsGapTest(unittest.TestCase):
    def test_short_gaps_in_seconds(self):
        self.assertEqual(T._fmt_gap(6 / 3600.0), "6 s")
        self.assertEqual(T._fmt_gap(0.5), "30 min")
        self.assertEqual(T._fmt_gap(2.0), "2.0 h")
        self.assertEqual(T._plural(2, "cache miss"), "2 cache misses")


class OneHourSubagentWriteTest(unittest.TestCase):
    def test_finishing_request_option_does_not_count_1h_writes_twice(self):
        fx = Fixture(self)
        fx.sub("projA", "sess1", Run("f1").first(0, 2, STARTUP_A, "b", usage(0, 30000, w1h=30000), ttl="1h"))
        o = fx.report()["spend"]["mid_run_misses"]["subagents"]["options"]["one_hour_ttl_on_finishing_request_only"]
        # The prompt was already written at the 1h price: the option adds (almost) nothing.
        self.assertLess(o["usd_extra"], 0.01)


# --------------------------------------------------------------------------- start-up blocks one by one

STARTUP_GIT = [STARTUP_A[0], {"type": "text", "text": SR + "fake git status, another branch"}, STARTUP_A[2]]


class BlockComparisonTest(unittest.TestCase):
    def pair(self, startup1, startup2, shape2=None):
        fx = Fixture(self)
        fx.sub("projA", "sess1", Run("b1").first(0, 3, startup1, "brief b1", usage(0, 30000)))
        r2 = Run("b2").first(60, 63, startup2, "brief b2", usage(18000, 21000))
        if shape2:
            for rec in r2.lines:
                if rec["type"] == "api-request":
                    rec["shapeHash"] = shape2
        fx.sub("projA", "sess1", r2)
        return fx, fx.report()

    def text(self, fx, *extra):
        return run_main("--projects-dir", fx.root, *extra)[1]

    def test_git_status_differs_rules_identical(self):
        fx, r = self.pair(STARTUP_A, STARTUP_GIT)
        c = r["startup_blocks_vs_previous_sibling"]
        lo = c["loose"]["all_agent_types"]
        self.assertEqual((c["loose"]["pairs"], lo["three_blocks_both"], lo["rules_same"], lo["git_status_same"],
                          lo["attribution_same"], lo["all_leading_blocks_same"]), (1, 1, 1, 0, 1, 0))
        self.assertEqual(c["strict"]["pairs"], 0)    # the strict pairing hides this pair
        self.assertEqual(r["avoidable_startup_writes"]["conservative"]["spawns"], 0)
        a = c["loose"]["breakpoint_just_before_brief"]
        b = c["loose"]["breakpoint_at_end_of_rules_block"]
        self.assertEqual((a["pairs"], a["tokens"]), (0, "n/a"))
        self.assertEqual(b["pairs"], 1)
        self.assertTrue(0 < b["tokens"])
        self.assertGreater(b["usd"], 0)
        out = self.text(fx)
        self.assertIn("(a) just before the brief", out)
        self.assertIn("n/a (no qualifying pair; 0 pairs qualify)", out)
        self.assertIn("git status in 0 of 1", r["share_block"])
        self.assertIn("before the brief n/a (no qualifying pair)", r["share_block"])

    def test_rules_tokens_are_byte_share_of_startup(self):
        fx, r = self.pair(STARTUP_A, STARTUP_A)
        c = r["startup_blocks_vs_previous_sibling"]
        a = c["loose"]["breakpoint_just_before_brief"]
        b = c["loose"]["breakpoint_at_end_of_rules_block"]
        rules_share = len(STARTUP_A[0]["text"]) / sum(len(x["text"]) for x in STARTUP_A)
        self.assertAlmostEqual(b["tokens"], a["tokens"] * rules_share, delta=1)
        # The strict pairing's before-the-brief figure is the existing conservative figure.
        cons = r["avoidable_startup_writes"]["conservative"]
        s = c["strict"]["breakpoint_just_before_brief"]
        self.assertEqual((s["tokens"], s["usd"], s["pairs"]), (cons["tokens"], cons["usd"], cons["spawns"]))
        self.assertEqual(c["loose"]["all_agent_types"]["all_leading_blocks_same"], 1)

    def test_rules_block_differs(self):
        _, r = self.pair(STARTUP_A, STARTUP_B)
        lo = r["startup_blocks_vs_previous_sibling"]["loose"]
        t = lo["all_agent_types"]
        self.assertEqual((t["rules_same"], t["git_status_same"], t["attribution_same"]), (0, 1, 1))
        self.assertEqual(lo["breakpoint_at_end_of_rules_block"]["tokens"], "n/a")
        self.assertEqual(lo["breakpoint_just_before_brief"]["tokens"], "n/a")

    def test_tools_system_differ(self):
        _, r = self.pair(STARTUP_A, STARTUP_A, shape2="shape-other")
        lo = r["startup_blocks_vs_previous_sibling"]["loose"]
        self.assertEqual(lo["all_agent_types"]["tools_system_differ"], 1)
        self.assertEqual(lo["all_agent_types"]["all_leading_blocks_same"], 1)
        self.assertEqual(lo["breakpoint_just_before_brief"]["pairs"], 0)
        self.assertEqual(lo["breakpoint_at_end_of_rules_block"]["pairs"], 0)

    def test_fewer_than_three_blocks(self):
        fx, r = self.pair(STARTUP_A[:2], STARTUP_A[:2])
        lo = r["startup_blocks_vs_previous_sibling"]["loose"]
        t = lo["all_agent_types"]
        self.assertEqual((t["three_blocks_both"], t["other_layout"], t["all_leading_blocks_same"]), (0, 1, 1))
        self.assertEqual((t.get("rules_same"), t.get("git_status_same")), (0, 0))
        self.assertGreater(lo["breakpoint_just_before_brief"]["tokens"], 0)
        self.assertEqual(lo["breakpoint_at_end_of_rules_block"]["tokens"], "n/a")
        self.assertIn("roles n/a: no pair with 3 leading blocks", r["share_block"])
        self.assertIn("at the end of the rules block n/a (no 3-block pairs)", r["share_block"])
        # 3 blocks against 2: compared only as a whole.
        _, r = self.pair(STARTUP_A, STARTUP_A[:2])
        t = r["startup_blocks_vs_previous_sibling"]["loose"]["all_agent_types"]
        self.assertEqual((t["block_count_differs"], t["three_blocks_both"], t["all_leading_blocks_same"]), (1, 0, 0))

    def test_no_request_bodies(self):
        fx = Fixture(self)
        for name, t in (("n1", 0), ("n2", 60)):
            fx.sub("projA", "sess1", usage_only(Run(name).first(t, t + 3, STARTUP_A, "b", usage(0, 30000))))
        r = fx.report()
        c = r["startup_blocks_vs_previous_sibling"]
        self.assertEqual(c["status"], "n/a (no request bodies recorded)")
        self.assertEqual(c["loose"]["all_agent_types"]["without_request_bodies"], 1)
        self.assertIn("Start-up blocks vs previous sibling (same session, type and model, within 5 min): n/a (no "
                      "request bodies recorded)", r["share_block"])
        self.assertIn("n/a (no request bodies recorded)", self.text(fx))
        ShareBlockTest.check_form(self, r["share_block"])

    def test_no_spawns_and_no_pairs(self):
        fx = Fixture(self)
        fx.parent("projA", "sess1", Run("main", qs="repl_main_thread").first(0, 3, STARTUP_A, "b", usage(0, 9)))
        self.assertIn("within 5 min): n/a (no spawns)", fx.report()["share_block"])
        fx = Fixture(self)
        fx.sub("projA", "sess1", Run("p1").first(0, 4, STARTUP_A, "b1", usage(0, 30000)))
        fx.sub("projA", "sess1", Run("p2").first(1, 5, STARTUP_A, "b2", usage(0, 30000)))   # parallel
        self.assertIn("within 5 min): n/a (no spawn followed a finished sibling within 5 min)",
                      fx.report()["share_block"])

    def test_planted_block_text_is_never_printed(self):
        planted = ["PLANTED-RULES-acme-claude-md", "PLANTED-GIT-feature/acme-secret-branch",
                   "PLANTED-ATTRIB-acme-coauthor"]
        s1 = [{"type": "text", "text": SR + p + " /home/someone/acme-proj"} for p in planted]
        s2 = [s1[0], {"type": "text", "text": SR + planted[1] + "-changed"}, s1[2]]
        fx = Fixture(self)
        fx.sub("projA", "sess1", Run("z1", agent_type="acme-secret-agent", qs="agent:acme-secret-agent")
               .first(0, 3, s1, "brief", usage(0, 30000)), agent_type="acme-secret-agent")
        fx.sub("projA", "sess1", Run("z2", agent_type="acme-secret-agent", qs="agent:acme-secret-agent")
               .first(60, 63, s2, "brief", usage(18000, 21000)), agent_type="acme-secret-agent")
        r = fx.report()
        self.assertIn("custom-1", r["startup_blocks_vs_previous_sibling"]["loose"]["by_agent_type"])
        for extra in ([], ["--json"], ["--share"]):
            out = self.text(fx, *extra)
            for secret in planted + ["acme", "/home/someone", "projA", "sess1", fx.root]:
                self.assertNotIn(secret, out, (extra, secret))
            self.assertIsNone(re.search(r"\b[0-9a-f]{64}\b", out), extra)   # no hashes


if __name__ == "__main__":
    unittest.main()
