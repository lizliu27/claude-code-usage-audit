"""Unit tests for subagent_tax.py using tiny synthetic transcripts (all content made up)."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import subagent_tax as T  # noqa: E402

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

    def first(self, t_req, t_resp, startup, brief, u, params=None, cache_points=None):
        m0 = {"role": "user", "content": startup + [{"type": "text", "text": brief},
                                                    {"type": "text", "text": SR + "fake trailer"}]}
        h0, h1 = "h0-" + self.name, "h1-" + self.name
        self.lines += [
            {"type": "api-request-shape", "shapeHash": "shape-" + self.model, "shape": {"tools": []}},
            {"type": "api-request-blob", "hash": h0, "message": m0},
            {"type": "api-request-blob", "hash": h1, "message": LATER},
        ]
        return self._request(t_req, t_resp, u, tail=[h0, h1], keep=0, base=None, params=params,
                             cache_points=cache_points)

    def turn(self, t_req, t_resp, u, tools=(), model=None, keep=None, base="prev", shape=None):
        h = "t%d-%s" % (self.n, self.name)
        self.lines.append({"type": "api-request-blob", "hash": h, "message": {"role": "user", "content": "x"}})
        return self._request(t_req, t_resp, u, tail=[h], keep=self.prev_count if keep is None else keep,
                             base=self.prev_id if base == "prev" else base, tools=tools, model=model,
                             shape=shape)

    def _request(self, t_req, t_resp, u, tail, keep, base, params=None, tools=(), model=None, shape=None,
                 cache_points=None):
        self.n += 1
        rid = "req%d-%s" % (self.n, self.name)
        model = model or self.model
        cps = cache_points or [["system", 0], ["system", 1], ["messages", 1, "content", 0]]
        rec = {"type": "api-request", "id": rid, "timestamp": ts(t_req), "version": "9.9.9",
               "querySource": self.qs, "shapeHash": shape or ("shape-" + self.model),
               "params": dict({"model": model}, **(params or {})), "keep": keep, "tail": tail,
               "cacheControl": [{"path": p, "value": {"type": "ephemeral"}} for p in cps]}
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
        self.assertTrue(6 <= len(lines) <= 9, block)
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
        self.assertIn("Subagent spawns: 5, 2026-11-01 to 2026-11-01", block)
        self.assertIn("Subagent spend: $%.2f (priced models only), %s%% of all spend" % (
            b["subagents"]["usd_total"], b["subagent_share_of_usd_pct"]), block)
        lr = sp["context_growth"]["spawns_over_50_turns"]
        self.assertIn("more than 50 turns: 0 of 5, %s%% of subagent dollars" % lr["share_of_subagent_usd_pct"], block)
        v = sp["mid_run_misses"]["subagents"]["options"]["resume_within_5_min"]
        self.assertIn("cache expired: 1, $%.2f extra, %s%% of subagent dollars"
                      % (v["usd_avoidable"], v["share_of_subagent_usd_pct"]), block)
        self.assertIn("Median start-up context per spawn: %s bytes"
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
        self.assertNotIn("n/a", r["share_block"])

    def test_no_spawns_is_na_not_zero(self):
        fx = Fixture(self)
        fx.parent("projA", "sess1", Run("main", qs="repl_main_thread").first(0, 3, STARTUP_A, "b", usage(0, 9)))
        block = fx.report()["share_block"]
        self.check_form(block)
        self.assertIn("Subagent spawns: none found", block)
        self.assertIn("Subagent spend: n/a (no spawns)", block)
        self.assertIn("more than 50 turns: n/a", block)
        self.assertIn("cache expired: n/a", block)
        self.assertIn("#112089): n/a (no request bodies recorded)", block)
        self.assertIn("start-up context per spawn: n/a", block)
        self.assertNotIn("$0", block)

    def test_no_request_bodies(self):
        fx = Fixture(self)
        for name, t in (("n1", 0), ("n2", 60)):
            fx.sub("projA", "sess1", usage_only(Run(name).first(t, t + 3, STARTUP_A, "b", usage(0, 30000))))
        block = fx.report()["share_block"]
        self.check_form(block)
        self.assertIn("Subagent spend: $", block)
        self.assertIn("#112089): n/a (no request bodies recorded)", block)
        self.assertIn("start-up context per spawn: n/a (no request bodies recorded)", block)

    def test_unpriced_models(self):
        fx = Fixture(self)
        fx.sub("projA", "sess1", simple("u1", 0, model="claude-sonnet-5-1"))       # not in the price table
        fx.sub("projA", "sess1", simple("u2", 60, u=(18000, 21000), model="claude-sonnet-5-1"))
        r = fx.report()
        self.assertEqual(r["spend"]["bill"]["subagents"]["usd_total"], 0)
        block = r["share_block"]
        self.check_form(block)
        self.assertIn("Subagent spend: n/a (subagent models not in the price table)", block)
        self.assertIn("more than 50 turns: n/a", block)
        self.assertIn("cache expired: n/a", block)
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


if __name__ == "__main__":
    unittest.main()
