#!/usr/bin/env python3
"""claude-code-usage-audit: what is eating my Claude Code usage?

Reports, from local Claude Code transcripts, where all recorded usage goes (parent
sessions and subagents), ranked, with each item labelled ordinary work or avoidable
(and by what change, under what assumption). Sections: parent sessions (bill,
context growth, mid-session cache misses by cause), what fills the context,
subagents (bill, context growth, misses, hand-back size, duplicate reads, endings)
and the start-up context that each spawn writes to the prompt cache again
(issue https://github.com/anthropics/claude-code/issues/112089).

Dollars are API list prices, used as a proxy: subscription plans do not publish a
conversion from tokens to allowance.

Read-only. Python 3.8+ standard library only. Output holds only counts, token
numbers, dollars, UTC dates, built-in agent type and tool names, Claude model names
and Claude Code version numbers. Transcript text, paths and project names are never
printed: projects are project-1, project-2...; custom agent types are custom-1...;
MCP and custom tool names are mcp-tool-1..., other-tool-1...; model IDs that are not
plain claude-* names are other-model; file paths and subagent start-up blocks are
compared only as SHA-256 hashes in memory, never printed.

Usage:
    python3 usage_audit.py [--projects-dir DIR] [--since YYYY-MM-DD] [--json | --share]

Background: https://github.com/anthropics/claude-code/issues/112089
"""

import argparse
import bisect
import glob
import hashlib
import json
import os
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone

# --------------------------------------------------------------------------- constants

KNOWN_TYPES = {
    "assistant", "user", "attachment", "system", "api-request", "api-request-blob",
    "api-request-shape", "api-request-route", "data-flow-records", "summary",
}
BUILTIN_AGENT_TYPES = {
    "general-purpose", "Explore", "Plan", "statusline-setup", "claude-code-guide",
    "web-fetch", "output-style-setup", "fork", "claude",
}
# Claude Code's own tool names: printed as they are. Any other name (MCP, custom) is a placeholder.
BUILTIN_TOOLS = {
    "Read", "Write", "Edit", "MultiEdit", "NotebookEdit", "NotebookRead", "Bash", "BashOutput",
    "KillShell", "KillBash", "Glob", "Grep", "LS", "WebFetch", "WebSearch", "Task", "Agent",
    "TodoWrite", "TodoRead", "ExitPlanMode", "EnterPlanMode", "SlashCommand", "Skill", "ToolSearch",
    "SendMessage", "SubagentHandback", "TaskStop", "TaskOutput", "TaskCreate", "TaskUpdate",
    "TaskList", "TaskGet", "Monitor", "EnterWorktree", "ExitWorktree", "AskUserQuestion",
    "CronCreate", "CronDelete", "CronList", "ListAgents", "LSP", "WaitForMcpServers",
    "ListMcpResourcesTool", "ReadMcpResourceTool",
}
REMINDER_PREFIX = "<system-reminder>"
WINDOW_5M = 5 * 60
WINDOW_1H = 60 * 60
PAIR_MIN_S, PAIR_MAX_S = 5, 290      # the issue's "controlled pair" gap
# Only model names of a known family shape are printed; anything else is other-model.
SAFE_MODEL_RE = re.compile(r"^claude-(opus|sonnet|haiku|fable|mythos)-\d{1,2}(-\d{1,2})?$")
SAFE_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
SAFE_CACHE_POINT_RE = re.compile(r"^(system|messages|tools|content|\d+)(\.(system|messages|tools|content|\d+))*$")

# USD per million tokens, per token type.
# Source: https://platform.claude.com/docs/en/about-claude/pricing (Model pricing
# table), retrieved 2026-12-07. Global inference, standard speed, no batch.
# The page lists model names, not IDs; the IDs below follow the claude-<family>-<major>-<minor>
# form seen in transcripts. Models are matched exactly (after removing a provider prefix,
# a date or version suffix); any other ID is unpriced.
PRICE_TABLE = {
    #                    input,  5m write, 1h write, cache read, output
    "claude-fable-5-2": (8.00, 10.00, 16.00, 0.20, 40.00),
    "claude-mythos-5-2": (8.00, 10.00, 16.00, 0.20, 40.00),
    "claude-fable-5-1": (10.00, 12.50, 20.00, 0.25, 50.00),
    "claude-mythos-5-1": (10.00, 12.50, 20.00, 0.25, 50.00),
    "claude-fable-5": (10.00, 12.50, 20.00, 1.00, 50.00),
    "claude-mythos-5": (10.00, 12.50, 20.00, 1.00, 50.00),
    "claude-opus-5-5": (4.00, 5.00, 8.00, 0.20, 20.00),
    "claude-opus-5": (5.00, 6.25, 10.00, 0.50, 25.00),
    "claude-opus-4-8": (5.00, 6.25, 10.00, 0.50, 25.00),
    "claude-opus-4-7": (5.00, 6.25, 10.00, 0.50, 25.00),
    "claude-opus-4-6": (5.00, 6.25, 10.00, 0.50, 25.00),
    "claude-opus-4-5": (5.00, 6.25, 10.00, 0.50, 25.00),
    "claude-opus-4-1": (15.00, 18.75, 30.00, 1.50, 75.00),
    "claude-opus-4": (15.00, 18.75, 30.00, 1.50, 75.00),
    "claude-sonnet-5-5": (2.00, 2.50, 4.00, 0.10, 10.00),
    "claude-sonnet-5": (2.00, 2.50, 4.00, 0.20, 10.00),
    "claude-sonnet-4-6": (3.00, 3.75, 6.00, 0.30, 15.00),
    "claude-sonnet-4-5": (3.00, 3.75, 6.00, 0.30, 15.00),
    "claude-sonnet-4": (3.00, 3.75, 6.00, 0.30, 15.00),
    "claude-haiku-5-5": (0.10, 0.125, 0.20, 0.01, 0.50),       # prompts <= 100K tokens
    "claude-haiku-5-5@long": (0.50, 0.625, 1.00, 0.05, 2.50),  # prompts > 100K tokens
    "claude-haiku-4-5": (1.00, 1.25, 2.00, 0.10, 5.00),
}
PRICES_SOURCE = "https://platform.claude.com/docs/en/about-claude/pricing (retrieved 2026-12-07)"
PRICING_NOTE = ("List prices. Applied: per-model rates for each token type, the Haiku 5.5 rate above "
                "100K-token prompts, and 1.1x when usage reports inference_geo=us. Not modelled: fast "
                "mode (counted as unpriced), batch, negotiated or subscription pricing.")
TOKEN_TYPES = ("input", "write_5m", "write_1h", "read", "output")
P_IN, P_W5, P_W1H, P_READ, P_OUT = range(5)
TURN_BUCKETS = ((1, 5), (6, 10), (11, 25), (26, 50), (51, 100), (101, 10 ** 9))
TURN_INDEX_BUCKETS = ((1, 1), (2, 5), (6, 10), (11, 25), (26, 50), (51, 100), (101, 10 ** 9))
# Parent sessions run much longer than subagents, so their buckets reach further.
PARENT_TURN_BUCKETS = ((1, 10), (11, 50), (51, 100), (101, 250), (251, 500), (501, 10 ** 9))
PARENT_INDEX_BUCKETS = ((1, 1), (2, 10), (11, 50), (51, 100), (101, 250), (251, 500), (501, 10 ** 9))
# [lo, hi) hours, label. The first buckets matter where the main-conversation TTL is 5 minutes.
GAP_HOUR_BUCKETS = ((0, 0.25, "under 15 min"), (0.25, 1, "15-60 min"), (1, 2, "1-2 h"), (2, 8, "2-8 h"),
                    (8, 24, "8-24 h"), (24, 72, "24-72 h"), (72, None, "72 h or more"))
MISS_MIN_PREV_TOKENS = 2000   # ignore tiny prompts
MISS_READ_FRACTION = 0.5      # read < half of the previous prompt = the prefix was not reused
TASK_ID_RE = re.compile(r"<task-id>(\w+)</task-id>")
STATUS_RE = re.compile(r"<status>(\w+)</status>")
TS_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d+))?(Z|[+-]\d{2}:?\d{2})?$")


# --------------------------------------------------------------------------- small helpers

def parse_ts(value):
    """ISO timestamp -> epoch seconds. Accepts any number of fractional digits
    (Python 3.8-3.10 fromisoformat accepts only 3 or 6)."""
    if not isinstance(value, str):
        return None
    m = TS_RE.match(value.strip())
    if not m:
        return None
    frac = (m.group(2) or "")[:6].ljust(6, "0")
    tz = m.group(3) or "+00:00"
    if tz == "Z":
        tz = "+00:00"
    elif len(tz) == 5:
        tz = tz[:3] + ":" + tz[3:]
    try:
        return datetime.fromisoformat("%s.%s%s" % (m.group(1), frac, tz)).timestamp()
    except ValueError:
        return None


def utc_date(ts):
    return datetime.fromtimestamp(ts, timezone.utc).date().isoformat()


def _sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _bytes(obj):
    """Size in UTF-8 bytes. Bytes, not characters: bytes per token is far more even
    across scripts (e.g. CJK vs Latin text) than characters per token."""
    if isinstance(obj, list):
        return sum(_bytes(x) for x in obj)
    if isinstance(obj, dict):
        if isinstance(obj.get("text"), str):
            return len(obj["text"].encode("utf-8"))
        return len(json.dumps(obj, ensure_ascii=False).encode("utf-8"))
    if isinstance(obj, str):
        return len(obj.encode("utf-8"))
    return 0


def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else 0


def _dict(v):
    return v if isinstance(v, dict) else {}


def _list(v):
    return v if isinstance(v, list) else []


def _money(d):
    return round(d, 2)


def normalise_model(raw):
    """-> (display name, price key or None).

    Removes a provider prefix (anything before 'claude-'), and a trailing context tag
    ([1m]), version (-v1:0), Vertex date (@20261101) or date (-20261101); then matches
    the price table exactly. Unknown family-shaped names are shown but unpriced;
    anything else is shown as other-model."""
    if not isinstance(raw, str) or not raw:
        return "unknown", None
    i = raw.find("claude-")
    name = raw[i:] if i >= 0 else raw
    name = re.sub(r"\[[^\]]*\]$", "", name)
    name = re.sub(r"-v\d+(:\d+)?$", "", name)
    name = re.sub(r"@\d{8}$", "", name)
    name = re.sub(r"-\d{8}$", "", name)
    if name in PRICE_TABLE and "@" not in name:
        return name, name
    return (name if SAFE_MODEL_RE.match(name) else "other-model"), None


def price_for(price_key, prompt_tokens):
    if price_key == "claude-haiku-5-5" and prompt_tokens > 100000:
        price_key = "claude-haiku-5-5@long"
    return PRICE_TABLE.get(price_key) if price_key else None


def dist(values, nd=None):
    """n, p25, median, p75, sum. nd=None rounds to integers; nd=2 for dollars."""
    values = sorted(v for v in values if v is not None)
    if not values:
        return {"n": 0}
    q = [values[0]] * 3 if len(values) == 1 else statistics.quantiles(values, n=4, method="inclusive")
    r = (lambda v: round(v)) if nd is None else (lambda v: round(v, nd))
    return {"n": len(values), "p25": r(q[0]), "median": r(statistics.median(values)),
            "p75": r(q[2]), "sum": r(sum(values))}


def _bucket(n, buckets):
    for lo, hi in buckets:
        if lo <= n <= hi:
            return "%d+" % lo if hi >= 10 ** 9 else ("%d" % lo if lo == hi else "%d-%d" % (lo, hi))
    return "other"


def _bucket_order(label):
    return int(label.split("-")[0].rstrip("+"))


def _is_reminder(block):
    return isinstance(block, dict) and isinstance(block.get("text"), str) and \
        block["text"].lstrip().startswith(REMINDER_PREFIX)


def split_first_message(content):
    """Split messages[0] content into (start-up blocks, brief, rest).

    Start-up blocks = the leading run of <system-reminder> text blocks (CLAUDE.md
    files + memory index, git status, commit attribution). The brief is the first
    block that is not a reminder. Anything after the brief is 'rest'.
    """
    if isinstance(content, str):
        return [], content, []
    if not isinstance(content, list):
        return [], None, []
    i = 0
    while i < len(content) and _is_reminder(content[i]):
        i += 1
    if i >= len(content):
        return content, None, []
    return content[:i], content[i], content[i + 1:]


# --------------------------------------------------------------------------- reading

def read_jsonl(path, stats):
    """Stream dict records; count malformed lines instead of failing."""
    try:
        fh = open(path, "r", encoding="utf-8", errors="replace")
    except OSError:
        stats["unreadable_files"] += 1
        return
    with fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                stats["malformed_lines"] += 1
                continue
            if not isinstance(rec, dict):
                stats["malformed_lines"] += 1
                continue
            yield rec


def _request_summary(rec):
    """Keep only the fields the analyses need from an api-request record."""
    cache_points, ttls = [], []
    for c in _list(rec.get("cacheControl")):
        if isinstance(c, dict):
            cache_points.append(".".join(str(p) for p in _list(c.get("path"))))
            ttls.append(_dict(c.get("value")).get("ttl"))
    tail = rec.get("tail")
    tail = tail if isinstance(tail, list) and all(isinstance(h, str) for h in tail) else None
    params = _dict(rec.get("params"))
    keep = rec.get("keep")
    return {
        "id": rec.get("id"), "ts": parse_ts(rec.get("timestamp")),
        "base": rec.get("base") if isinstance(rec.get("base"), str) else None,
        "keep": keep if isinstance(keep, int) and not isinstance(keep, bool) else None,
        "tail": tail, "shape": rec.get("shapeHash") if isinstance(rec.get("shapeHash"), str) else None,
        "qs": rec.get("querySource") if isinstance(rec.get("querySource"), str) else None,
        "model": params.get("model") if isinstance(params.get("model"), str) else None,
        "params_sig": _sha([params.get("thinking"), params.get("output_config"),
                            params.get("context_management"), params.get("max_tokens")]),
        "ttl": 3600 if "1h" in ttls else 300,
        "cache_points": cache_points,
        "version": rec.get("version") if isinstance(rec.get("version"), str) else None,
    }


def _ingest(run, rec, path, seen_msg_ids):
    t = rec.get("type")
    run["record_types"][t if t in KNOWN_TYPES else "__unfamiliar__"] += 1
    if t == "api-request":
        if isinstance(rec.get("id"), str):
            run["requests"][rec["id"]] = _request_summary(rec)
    elif t == "system":
        if rec.get("subtype") == "compact_boundary":
            ts = parse_ts(rec.get("timestamp"))
            if ts is not None:
                run["compact_ts"].append(ts)
    elif t == "assistant":
        msg = _dict(rec.get("message"))
        if rec.get("isApiErrorMessage"):
            run["api_error"] = True
        if msg.get("model") == "<synthetic>":
            run["api_error"] = True
            return
        if run["attribution"] is None and isinstance(rec.get("attributionAgent"), str):
            run["attribution"] = rec["attributionAgent"]
        ts = parse_ts(rec.get("timestamp"))
        key = rec.get("requestRef") if isinstance(rec.get("requestRef"), str) else "msg:%s" % msg.get("id")
        u = msg.get("usage")
        if isinstance(u, dict):
            mid = msg.get("id")
            if mid is not None and seen_msg_ids.get(mid, path) != path:
                run["stats"]["duplicate_message_ids_skipped"] += 1
            else:
                if mid is not None:
                    seen_msg_ids[mid] = path
                prev = run["usage"].get(key)
                if prev is None or _int(u.get("output_tokens")) >= _int(prev["u"].get("output_tokens")):
                    run["usage"][key] = {"u": u, "model": msg.get("model"),
                                         "ts": ts if prev is None else prev["ts"],
                                         "version": rec.get("version"),
                                         "order": len(run["usage"]) if prev is None else prev["order"]}
        last = {"stop": msg.get("stop_reason"), "kinds": [], "text_bytes": 0, "key": key}
        for b in _list(msg.get("content")):
            if not isinstance(b, dict):
                continue
            last["kinds"].append(b.get("type"))
            if b.get("type") == "text":
                last["text_bytes"] += _bytes(b.get("text", ""))
            if b.get("type") != "tool_use":
                continue
            inp = _dict(b.get("input"))
            if b.get("id") is not None:
                if b.get("id") in run["tool_ids"]:
                    continue          # the same tool call repeated on another line
                run["tool_ids"].add(b.get("id"))
                if isinstance(b.get("name"), str):
                    run["tool_names"][b["id"]] = b["name"]      # raw name: never leaves memory
            if b.get("name") == "Read" and isinstance(inp.get("file_path"), str):
                off, lim = inp.get("offset"), inp.get("limit")
                off = off if isinstance(off, int) and not isinstance(off, bool) and off > 0 else 1
                lim = lim if isinstance(lim, int) and not isinstance(lim, bool) and lim > 0 else None
                run["reads"].append({"ts": ts, "id": b.get("id"), "start": off,
                                     "end": None if lim is None else off + lim,   # None = to end of file
                                     "partial": "offset" in inp or "limit" in inp,
                                     "path": hashlib.sha256(inp["file_path"].encode("utf-8")).hexdigest()})
            elif b.get("name") == "SubagentHandback":
                run["handbacks"].append({"ts": ts, "bytes": _bytes(inp.get("message", "")), "key": key})
        run["last"] = last
        end = run["turn_end"].setdefault(key, {"stop": None, "handback": False})
        if msg.get("stop_reason") is not None:
            end["stop"] = msg.get("stop_reason")
        if any(isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == "SubagentHandback"
               for b in _list(msg.get("content"))):
            end["handback"] = True
    elif t in ("user", "attachment"):
        content = _dict(rec.get("message")).get("content")
        if t == "attachment" and content is None and rec.get("attachment") is not None:
            content = json.dumps(rec.get("attachment"), ensure_ascii=False)
        if isinstance(content, list):
            for b in content:
                if isinstance(b, dict) and b.get("type") == "tool_result" and isinstance(b.get("tool_use_id"), str):
                    run["results"][b["tool_use_id"]] = _bytes(b.get("content"))
        _ingest_fill(run, rec, t, content)
        text = content if isinstance(content, str) else " ".join(
            b.get("text", "") for b in _list(content) if isinstance(b, dict) and isinstance(b.get("text"), str))
        if "<task-notification>" in text:
            for seg in text.split("<task-notification>")[1:]:
                tid, st = TASK_ID_RE.search(seg), STATUS_RE.search(seg)
                if tid and st:
                    v = st.group(1)
                    run["notif_status"][tid.group(1)] = v if v in ("completed", "failed", "killed") else "other"


def _text_bytes(content):
    """UTF-8 bytes of the text in a tool result or message; images are not counted
    (their token cost depends on pixel size, not on the encoded bytes)."""
    if isinstance(content, str):
        return len(content.encode("utf-8")), 0
    n = images = 0
    for b in _list(content):
        if isinstance(b, dict):
            if b.get("type") == "image" or b.get("type") == "document":
                images += 1
            elif isinstance(b.get("text"), str):
                n += len(b["text"].encode("utf-8"))
    return n, images


def _ingest_fill(run, rec, t, content):
    """Record what was added to the conversation, by source, with its time.

    Sources: tool results (by raw tool name, kept in memory only), attachments the
    harness rendered into the request ('rendered'), the user's own prompts, and
    harness-injected messages (skill or command bodies, reminders). Model output is
    taken later from measured output tokens."""
    ts = parse_ts(rec.get("timestamp"))
    if ts is None:
        return
    uid = rec.get("uuid")
    if isinstance(uid, str):
        if uid in run["fill_uuids"]:
            return
        run["fill_uuids"].add(uid)
    if t == "attachment":
        rendered = rec.get("rendered")
        if isinstance(rendered, list):
            run["fill"].append((ts, ("attachments",), _bytes(rendered)))
        return
    if rec.get("isVisibleInTranscriptOnly"):
        return
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else _list(content)
    for b in blocks:
        if not isinstance(b, dict):
            continue
        kind = b.get("type")
        if kind == "tool_result":
            tid = b.get("tool_use_id")
            if not isinstance(tid, str) or tid in run["fill_results"]:
                continue
            run["fill_results"].add(tid)
            n, images = _text_bytes(b.get("content"))
            run["fill"].append((ts, ("tool", tid), n))
            run["fill_images"] += images
        elif kind == "text" and isinstance(b.get("text"), str):
            text = b["text"]
            if rec.get("isCompactSummary"):
                continue          # part of the post-compaction context, counted there
            src = "harness messages" if (rec.get("isMeta") or text.lstrip().startswith(REMINDER_PREFIX)) \
                else "your prompts"
            run["fill"].append((ts, (src,), len(text.encode("utf-8"))))
        elif kind in ("image", "document"):
            run["fill_images"] += 1


def scan_file(path, stats, seen_msg_ids):
    """One streaming pass over a transcript. Returns a run, or None if a record
    could not be processed (the file is then skipped and counted)."""
    run = {"requests": {}, "usage": {}, "compact_ts": [], "reads": [], "results": {}, "handbacks": [],
           "notif_status": {}, "last": None, "turn_end": {}, "tool_ids": set(), "api_error": False, "attribution": None,
           "record_types": Counter(), "stats": stats,
           "tool_names": {}, "fill": [], "fill_uuids": set(), "fill_results": set(), "fill_images": 0}
    try:
        for rec in read_jsonl(path, stats):
            _ingest(run, rec, path, seen_msg_ids)
    except Exception:  # noqa: BLE001 - one bad file must not stop the run
        stats["files_skipped_bad_records"] += 1
        return None
    # Priced turns, ordered by request time.
    turns = []
    for key, rec in run["usage"].items():
        u = rec["u"]
        req = run["requests"].get(key)
        cc = _dict(u.get("cache_creation"))
        write = _int(u.get("cache_creation_input_tokens"))
        w1h = _int(cc.get("ephemeral_1h_input_tokens"))
        w5 = _int(cc.get("ephemeral_5m_input_tokens")) if cc else write
        if w5 + w1h != write:      # breakdown missing or inconsistent: treat the rest as 5m
            w5 = max(write - w1h, 0)
        raw_model = (req or {}).get("model") or rec["model"]
        display, pkey = normalise_model(raw_model)
        turn = {
            "key": key, "ts": (req or {}).get("ts") or rec["ts"], "model": display, "pkey": pkey,
            "input": _int(u.get("input_tokens")), "write_5m": w5, "write_1h": w1h,
            "read": _int(u.get("cache_read_input_tokens")), "output": _int(u.get("output_tokens")),
            "geo": u.get("inference_geo"), "speed": u.get("speed"),
            "ttl": req["ttl"] if req else (3600 if w1h else 300),
            "has_request": req is not None, "req": req, "order": rec["order"],
            "version": (req or {}).get("version") or rec.get("version"),
        }
        turn["prompt"] = turn["input"] + w5 + w1h + turn["read"]
        turn["cost"] = cost_of(turn)
        turns.append(turn)
    turns.sort(key=lambda x: (x["ts"] is None, x["ts"] or 0, x["order"]))
    for i, x in enumerate(turns):
        x["index"] = i + 1
    run["turns"] = turns
    run["unmatched_requests"] = sum(1 for k in run["requests"] if k not in run["usage"])
    run["nmsgs"] = {k: (r["keep"] or 0) + len(r["tail"] or []) for k, r in run["requests"].items()}
    for r in run["reads"]:
        r["bytes"] = run["results"].get(r["id"])
    run["results"] = None
    # Resolve tool results to their (raw) tool name; sort the fill records by time.
    run["fill"] = sorted(((ts, ("tool", run["tool_names"].get(k[1], "")) if k[0] == "tool" else k, n)
                          for ts, k, n in run["fill"]), key=lambda f: f[0])
    run["fill_uuids"] = run["fill_results"] = None
    run["handback_keys"] = {h["key"] for h in run["handbacks"]}
    # A request after which the agent had finished: it called the hand-back tool, or
    # its reply ended the turn (end_turn), as versions without SubagentHandback do.
    run["finished_keys"] = {k for k, e in run["turn_end"].items() if e["handback"] or e["stop"] == "end_turn"}
    run["end_key"] = run["last"]["key"] if run["last"] else None
    del run["stats"]
    return run


def fetch_blobs(path, hashes, stats):
    """Second streaming pass: only the blob messages named in `hashes`."""
    out = {}
    if not hashes:
        return out
    for rec in read_jsonl(path, Counter()):
        if rec.get("type") == "api-request-blob" and rec.get("hash") in hashes:
            out[rec["hash"]] = rec.get("message")
    return out


def cost_of(turn):
    """Dollars per token type for one request (None if the model is unpriced)."""
    p = price_for(turn["pkey"], turn["prompt"])
    if p is None or turn.get("speed") not in (None, "standard"):
        return None
    mult = 1.1 if turn.get("geo") == "us" else 1.0
    return {t: turn[t] * p[i] * mult / 1e6 for i, t in enumerate(TOKEN_TYPES)}


def _usd(turn):
    return sum(turn["cost"].values()) if turn["cost"] else 0.0


# --------------------------------------------------------------------------- spawns (v1)

def agent_type_raw(meta_type, run, first_req):
    """-> (raw name, is_builtin). The raw name never leaves memory."""
    qs = (first_req or {}).get("qs")
    if isinstance(qs, str) and qs.startswith("agent:builtin:") and qs[len("agent:builtin:"):] in BUILTIN_AGENT_TYPES:
        return qs[len("agent:builtin:"):], True
    name = meta_type or (qs.split(":")[-1] if isinstance(qs, str) and qs.startswith("agent:") else None) \
        or run["attribution"]
    if not name:
        return "unknown", True
    return name, name in BUILTIN_AGENT_TYPES


def build_spawn(path, run, stats):
    """The v1 view of one subagent: its first request, or None without usage."""
    if not run["turns"]:
        stats["spawns_without_usage"] += 1
        return None
    meta_type = None
    try:
        with open(path[:-len(".jsonl")] + ".meta.json", "r", encoding="utf-8") as fh:
            meta = json.load(fh)
        if isinstance(meta, dict) and isinstance(meta.get("agentType"), str):
            meta_type = meta["agentType"]
    except (OSError, ValueError):
        stats["missing_or_bad_meta"] += 1

    timed = [r for r in run["requests"].values() if r["ts"] is not None]
    first_req = min(timed, key=lambda r: r["ts"]) if timed else None
    turn = next((x for x in run["turns"] if first_req and x["key"] == first_req["id"]), None) or run["turns"][0]
    if turn["key"] != (first_req or {}).get("id"):
        first_req = turn["req"]
    raw_type, builtin = agent_type_raw(meta_type, run, first_req)
    first_resp = run["usage"][turn["key"]]["ts"]
    version = turn["version"]
    sp = {
        "_agent_raw": raw_type, "_builtin": builtin, "model": turn["model"], "pkey": turn["pkey"],
        "ts": turn["ts"], "resp_ts": first_resp,
        "version": version if isinstance(version, str) and SAFE_VERSION_RE.match(version) else "other",
        "input": turn["input"], "write": turn["write_5m"] + turn["write_1h"], "read": turn["read"],
        "write_5m": turn["write_5m"], "write_1h": turn["write_1h"], "evidence": "usage-only",
    }
    if first_req is not None and not first_req["tail"]:
        stats["first_request_body_incomplete"] += 1
    elif first_req is not None and (first_req["keep"] or 0) == 0:
        blobs = fetch_blobs(path, set(first_req["tail"]), stats)
        msgs = [blobs.get(h) for h in first_req["tail"]]
        if all(isinstance(m, dict) for m in msgs):
            startup, brief, rest = split_first_message(msgs[0].get("content"))
            later = msgs[1:]
            cps = [c if SAFE_CACHE_POINT_RE.match(c) else "other" for c in first_req["cache_points"]]
            # A breakpoint inside messages[0] before the brief would cache the start-up blocks.
            bp_before_brief = any(re.match(r"^messages\.0\.content\.(\d+)$", c) and
                                  int(c.rsplit(".", 1)[1]) < len(startup) for c in cps)
            sp.update({
                "evidence": "request-body", "shape_hash": first_req["shape"],
                "params_sig": first_req["params_sig"],
                "startup_hash": _sha(startup) if startup else None, "startup_blocks": len(startup),
                # Per-block hashes and sizes, for the block-by-block sibling comparison. In memory only.
                "_block_hashes": [_sha(b) for b in startup], "startup_block_bytes": [_bytes(b) for b in startup],
                "startup_bytes": _bytes(startup), "brief_bytes": _bytes(brief) if brief is not None else 0,
                "after_brief_bytes": _bytes(rest) + sum(_bytes(m.get("content")) for m in later),
                "post_brief_hash": _sha([rest] + [m.get("content") for m in later]),
                "cache_points": cps, "breakpoint_before_brief": bp_before_brief,
            })
        else:
            stats["first_request_body_incomplete"] += 1
    return sp


# --------------------------------------------------------------------------- discovery

def discover(projects_dir, since_ts, stats):
    """Scan all subagent and parent transcripts once (streaming).

    Returns (spawns, sub_runs, parent_runs). Every subagent is loaded so that
    spawns before --since can still serve as predecessors / first readers; the
    'in_range' flag says which ones are reported."""
    seen = {}
    spawns, sub_runs = [], []
    record_types = Counter()
    paths = sorted(glob.glob(os.path.join(projects_dir, "*", "*", "subagents", "agent-*.jsonl")))
    stats["subagent_files"] = len(paths)
    for path in paths:
        run = scan_file(path, stats, seen)
        if run is None:
            continue
        record_types.update(run["record_types"])
        session_dir = os.path.dirname(os.path.dirname(path))
        start = run["turns"][0]["ts"] if run["turns"] else None
        in_range = since_ts is None or (start is not None and start >= since_ts)
        meta = {"_session": session_dir, "_project": os.path.dirname(session_dir),
                "agent_id": os.path.basename(path)[len("agent-"):-len(".jsonl")], "in_range": in_range}
        sub_runs.append((meta, run))
        sp = build_spawn(path, run, stats)
        if sp is None:
            continue
        sp.update({"_session": meta["_session"], "_project": meta["_project"], "in_range": in_range})
        if not in_range:
            stats["spawns_before_since_used_only_as_predecessors"] += 1
        spawns.append(sp)
    # Anonymise projects and custom agent types by order of first appearance.
    order, custom = {}, {}
    for sp in sorted(spawns, key=lambda s: (s["ts"] or 0)):
        order.setdefault(sp["_project"], "project-%d" % (len(order) + 1))
        if not sp["_builtin"]:
            custom.setdefault(sp["_agent_raw"], "custom-%d" % (len(custom) + 1))
    for sp in spawns:
        sp["project"] = order[sp["_project"]]
        sp["agent_type"] = sp["_agent_raw"] if sp["_builtin"] else custom[sp["_agent_raw"]]

    parent_runs = {}
    ppaths = sorted(glob.glob(os.path.join(projects_dir, "*", "*.jsonl")))
    stats["parent_files"] = len(ppaths)
    for path in ppaths:
        run = scan_file(path, stats, seen)
        if run is None:
            continue
        times = [x["ts"] for x in run["turns"] if x["ts"] is not None] + \
            [r["ts"] for r in run["requests"].values() if r["ts"] is not None]
        start = min(times) if times else None
        # Same rule as subagents: a session is in range if its first request is on or after --since.
        run["in_range"] = since_ts is None or (start is not None and start >= since_ts)
        run["in_range_turns"] = run["turns"] if run["in_range"] else []
        parent_runs[path[:-len(".jsonl")]] = run
    return spawns, sub_runs, parent_runs, record_types


# --------------------------------------------------------------------------- v1: start-up analysis

def same_prefix(a, b):
    """Identical-prefix test. Request-body spawns pair only with request-body spawns
    (model, tools+system shape, request params, start-up block hash); usage-only
    spawns pair only with usage-only spawns on model + agent type (weaker)."""
    if a["evidence"] != b["evidence"]:
        return False
    if a["evidence"] == "request-body":
        return (a["model"] == b["model"] and a["shape_hash"] == b["shape_hash"]
                and a["params_sig"] == b["params_sig"]
                and a["startup_hash"] is not None and a["startup_hash"] == b["startup_hash"])
    return a["model"] == b["model"] and a["_agent_raw"] == b["_agent_raw"]


def find_predecessors(spawns, scope_key, require_done=True):
    """For each spawn: (gap s, predecessor) to the most recent earlier spawn in the
    same scope with an identical prefix whose first response had arrived before
    this spawn's first request ((None, None) if none). With require_done=False,
    siblings still in flight count too."""
    groups = defaultdict(list)
    for sp in spawns:
        if sp["ts"] is not None:
            groups[sp[scope_key]].append(sp)
    gaps = {}
    for members in groups.values():
        members.sort(key=lambda s: s["ts"])
        for i, sp in enumerate(members):
            gap = prev = None
            for cand in reversed(members[:i]):
                done = cand["resp_ts"] if cand["resp_ts"] is not None else cand["ts"]
                if same_prefix(cand, sp) and sp["ts"] >= cand["ts"] and (done <= sp["ts"] or not require_done):
                    gap, prev = sp["ts"] - cand["ts"], cand
                    break
            gaps[id(sp)] = (gap, prev)
    return gaps


def message_token_estimates(sp, read_by_shape):
    """Estimate tokens of the start-up blocks and of everything after the brief.

    With breakpoints at system.0, system.1 and the last block, cache_read covers
    tools+system and (write + uncached input) covers the messages. Each part's
    share of message bytes is scaled onto those message tokens. If nothing was
    read (cold tools+system), the smallest positive read of the same shape is
    subtracted first; with no such reference, no estimate.
    """
    if sp["evidence"] != "request-body":
        return None, None
    total = sp["write"] + sp["read"] + sp["input"]
    prefix = read_by_shape.get(sp["shape_hash"]) if sp["read"] == 0 else min(sp["read"], read_by_shape.get(
        sp["shape_hash"], sp["read"]))
    if prefix is None:
        return None, None
    msg_tokens = max(total - prefix, 0)
    msg_bytes = sp["startup_bytes"] + sp["brief_bytes"] + sp["after_brief_bytes"]
    if msg_bytes <= 0:
        return None, None
    sp["msg_tokens"], sp["msg_bytes"] = msg_tokens, msg_bytes
    return (round(msg_tokens * sp["startup_bytes"] / msg_bytes),
            round(msg_tokens * sp["after_brief_bytes"] / msg_bytes))


def _solve(a, b):
    """Gaussian elimination for a small dense system; None if singular."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(m[r][c]))
        if abs(m[piv][c]) < 1e-12:
            return None
        m[c], m[piv] = m[piv], m[c]
        for r in range(n):
            if r != c:
                f = m[r][c] / m[c][c]
                m[r] = [x - f * y for x, y in zip(m[r], m[c])]
    return [m[i][n] / m[i][i] for i in range(n)]


def byte_share_self_check(spawns):
    """Least-squares fit: message tokens ~ a*start-up bytes + b*brief bytes +
    c*after-brief bytes + d. If a differs from b and c, byte share mis-splits."""
    rows = [(s["startup_bytes"], s["brief_bytes"], s["after_brief_bytes"], s["msg_tokens"])
            for s in spawns if s.get("msg_tokens") is not None]
    if len(rows) < 8:
        return {"status": "n/a (fewer than 8 spawns with an estimate)"}
    xs = [[r[0], r[1], r[2], 1.0] for r in rows]
    ata = [[sum(x[i] * x[j] for x in xs) for j in range(4)] for i in range(4)]
    aty = [sum(x[i] * r[3] for x, r in zip(xs, rows)) for i in range(4)]
    coef = _solve(ata, aty)
    if coef is None:
        return {"status": "n/a (byte sizes do not vary enough to fit)"}
    fitted = [coef[0] * r[0] for r in rows]
    share = [r[3] * r[0] / (r[0] + r[1] + r[2]) for r in rows if (r[0] + r[1] + r[2])]
    mf, ms = statistics.median(fitted), statistics.median(share)
    return {"status": "ok", "spawns": len(rows),
            "tokens_per_byte": {"startup": round(coef[0], 3), "brief": round(coef[1], 3),
                                "after_brief": round(coef[2], 3)},
            "intercept_tokens": round(coef[3]),
            "median_startup_tokens_fit": round(mf), "median_startup_tokens_byte_share": round(ms),
            "byte_share_vs_fit_pct": round(100 * (ms - mf) / mf, 1) if mf else None}


def analyse(all_spawns, stats, record_types):
    spawns = [s for s in all_spawns if s["in_range"]]
    out = {"sources": dict(stats),
           "record_types_in_subagent_files": {k: v for k, v in record_types.items() if k in KNOWN_TYPES},
           "unfamiliar_record_count": record_types.get("__unfamiliar__", 0),
           "since_rule": "a spawn or parent session is in range if its first request is on or after --since; "
                         "earlier spawns still serve as predecessors and first readers"}
    dates = sorted(utc_date(s["ts"]) for s in spawns if s["ts"] is not None)
    body = [s for s in spawns if s["evidence"] == "request-body"]
    out["spawns"] = {
        "count": len(spawns), "first_date_utc": dates[0] if dates else None,
        "last_date_utc": dates[-1] if dates else None,
        "evidence": dict(Counter(s["evidence"] for s in spawns)),
        "projects": dict(Counter(s["project"] for s in spawns)),
        "claude_code_versions": dict(Counter(s["version"] for s in spawns)),
        "cache_points_on_first_request": dict(Counter(" | ".join(s["cache_points"]) for s in body)),
        "first_requests_with_breakpoint_before_brief": sum(1 for s in body if s["breakpoint_before_brief"]),
        "write_ttl": {"5m_only": sum(1 for s in spawns if s["write_5m"] and not s["write_1h"]),
                      "1h_any": sum(1 for s in spawns if s["write_1h"]),
                      "no_write": sum(1 for s in spawns if not s["write_5m"] and not s["write_1h"])},
    }
    if not all_spawns:
        out["note"] = ("No subagent transcripts found under <project>/<session>/subagents/. Older Claude "
                       "Code versions stored subagent turns inside the main session file; those are "
                       "not covered by this tool.")

    def block(group):
        return {"count": len(group), "cache_read": dist([s["read"] for s in group]),
                "cache_write": dist([s["write"] for s in group]),
                "uncached_input": dist([s["input"] for s in group])}

    out["first_request"] = {"all": block(spawns),
                            "read_zero": block([s for s in spawns if s["read"] == 0]),
                            "read_positive": block([s for s in spawns if s["read"] > 0])}
    for key in ("agent_type", "model"):
        groups = defaultdict(list)
        for s in spawns:
            groups[s[key]].append(s)
        out["first_request"]["by_" + key] = {k: block(v) for k, v in sorted(groups.items())}

    # Smallest positive read per shape ~ tools+system (all spawns, incl. before --since).
    reads = defaultdict(list)
    for s in all_spawns:
        if s["evidence"] == "request-body" and s["read"] > 0:
            reads[s["shape_hash"]].append(s["read"])
    read_by_shape = {k: min(v) for k, v in reads.items()}
    for s in all_spawns:
        s["startup_tokens_est"], s["post_brief_tokens_est"] = message_token_estimates(s, read_by_shape)
        # Start-up already served from cache (e.g. a future breakpoint before the brief)?
        ref = read_by_shape.get(s.get("shape_hash"))
        s["startup_cached"] = bool(s.get("breakpoint_before_brief")) or bool(
            s["startup_tokens_est"] and ref is not None and s["read"] >= ref + 0.5 * s["startup_tokens_est"]
            and s["read"] > ref)
    out["first_message_layout"] = {
        "startup_blocks": dict(Counter(str(s["startup_blocks"]) for s in body)),
        "startup_bytes": dist([s["startup_bytes"] for s in body]),
        "brief_bytes": dist([s["brief_bytes"] for s in body]),
        "after_brief_bytes": dist([s["after_brief_bytes"] for s in body]),
        "startup_tokens_est": dist([s["startup_tokens_est"] for s in spawns]),
        "post_brief_tokens_est": dist([s["post_brief_tokens_est"] for s in spawns]),
        "spawns_without_estimate": sum(1 for s in body if s["startup_tokens_est"] is None),
        "first_requests_reading_startup_from_cache": sum(1 for s in spawns if s["startup_cached"]),
        "byte_share_self_check": byte_share_self_check(spawns),
    }

    gaps_session = find_predecessors(all_spawns, "_session")
    gaps_project = find_predecessors(all_spawns, "_project")
    gaps_any = find_predecessors(all_spawns, "_project", require_done=False)
    n = len(spawns)

    def share(lst):
        return {"spawns": len(lst), "pct": round(100.0 * len(lst) / n, 1) if n else 0.0}

    def hits(gaps, window, evidence=None):
        return [s for s in spawns if gaps[id(s)][0] is not None and gaps[id(s)][0] <= window
                and (evidence is None or s["evidence"] == evidence)]

    warm = {}
    for ev in ("request-body", "usage-only"):
        if not any(s["evidence"] == ev for s in spawns):
            continue
        w5 = {id(s) for s in hits(gaps_project, WINDOW_5M, ev)}
        w1 = {id(s) for s in hits(gaps_project, WINDOW_1H, ev)}
        par5 = [s for s in hits(gaps_any, WINDOW_5M, ev) if id(s) not in w5]
        par1 = [s for s in hits(gaps_any, WINDOW_1H, ev) if id(s) not in w1]
        warm[ev] = {
            "evidence_used": (
                "same model, tools+system shape, request params (thinking/effort/max_tokens/context "
                "management) and SHA-256 of the leading <system-reminder> blocks of messages[0]"
                if ev == "request-body" else
                "WEAKER: same model and agent type only; prefix identity not verified"),
            "same_session_5m": share(hits(gaps_session, WINDOW_5M, ev)),
            "same_session_1h": share(hits(gaps_session, WINDOW_1H, ev)),
            "same_project_5m": share(hits(gaps_project, WINDOW_5M, ev)),
            "same_project_1h": share(hits(gaps_project, WINDOW_1H, ev)),
            "including_in_flight_5m": share(hits(gaps_any, WINDOW_5M, ev)),
            "including_in_flight_1h": share(hits(gaps_any, WINDOW_1H, ev)),
            "parallel_only_5m": share(par5),
            "parallel_only_5m_with_zero_read": sum(1 for s in par5 if s["read"] == 0),
            "parallel_only_1h": share(par1),
        }
    out["warm_predecessor"] = {
        "rule": "predecessor's first response arrived before this spawn's first request (siblings "
                "still in flight cannot share a cache entry; no breakpoint helps them)",
        "by_evidence": warm,
    }

    pairs = [(gaps_project[id(s)][1], s) for s in body
             if gaps_project[id(s)][0] is not None and PAIR_MIN_S <= gaps_project[id(s)][0] <= PAIR_MAX_S]
    second = [b for _, b in pairs]

    def extra_read(b):
        ref = read_by_shape.get(b["shape_hash"])
        return None if ref is None else b["read"] - ref

    m_read, m_write = dist([b["read"] for b in second]), dist([b["write"] for b in second])
    m_start = dist([b["startup_tokens_est"] for b in second])
    out["controlled_pairs"] = {
        "count": len(pairs),
        "same_session": sum(1 for a, b in pairs if a["_session"] == b["_session"]),
        "second_cache_read": m_read, "second_cache_write": m_write,
        "second_read_minus_tools_system_read": dist([extra_read(b) for b in second]),
        "second_startup_tokens_est": m_start,
        "second_read_covered_startup": sum(1 for b in second if b["startup_cached"]),
        "rough_expected_second_with_breakpoint": (
            {"read": m_read["median"] + m_start["median"], "write": m_write["median"] - m_start["median"],
             "note": "rough: median second read + median start-up estimate; median second write minus it"}
            if m_read.get("n") and m_start.get("n") else "n/a"),
    }

    def avoidable(spawn_list, include_post_brief=False):
        tokens, usd, unpriced, with_est, already = 0, 0.0, 0, 0, 0
        for s in spawn_list:
            if s["startup_cached"]:
                already += 1
                continue
            t = s["startup_tokens_est"]
            if t is None:
                continue
            prev = gaps_project[id(s)][1]
            if include_post_brief and prev is not None and prev.get("post_brief_hash") == s.get("post_brief_hash") \
                    and s["post_brief_tokens_est"] is not None:
                t += s["post_brief_tokens_est"]
            with_est += 1
            tokens += t
            p = price_for(s["pkey"], 0)
            if p is None:
                unpriced += t
            else:
                usd += t * (p[P_W5] - p[P_READ]) / 1e6
        if with_est == 0:
            return {"spawns": len(spawn_list), "spawns_with_estimate": 0, "tokens": "n/a", "usd": "n/a",
                    "already_cached": already}
        return {"spawns": len(spawn_list), "spawns_with_estimate": with_est, "tokens": tokens,
                "usd": _money(usd), "unpriced_tokens": unpriced, "already_cached": already}

    wide = hits(gaps_project, WINDOW_1H, "request-body")
    wider = avoidable(wide, include_post_brief=True)
    extra_1h = sum(s["write"] * (price_for(s["pkey"], 0)[P_W1H] - price_for(s["pkey"], 0)[P_W5]) / 1e6
                   for s in spawns if price_for(s["pkey"], 0))
    if isinstance(wider["usd"], float):
        wider["extra_usd_for_1h_writes_on_all_first_requests"] = _money(extra_1h)
        wider["net_usd"] = _money(wider["usd"] - extra_1h)
    st_tok, st_usd = 0, 0.0
    for s in spawns:
        p = price_for(s["pkey"], 0)
        if s["startup_tokens_est"] and not s["startup_cached"] and p:
            st_tok += s["startup_tokens_est"]
            st_usd += s["startup_tokens_est"] * p[P_W5] / 1e6
    out["avoidable_startup_writes"] = {
        "label": "estimated; harness change (cache breakpoint after the start-up blocks)",
        "first_request_cache_write_total": sum(s["write"] for s in spawns),
        "startup_tokens_written_total_est": st_tok,
        "startup_write_usd_est": _money(st_usd),
        "conservative": dict(avoidable(hits(gaps_session, WINDOW_5M, "request-body")), assumption=(
            "Breakpoint after the start-up blocks (before the brief). Only spawns whose identical-prefix "
            "predecessor is in the same parent session, had its first response back, and sent its first "
            "request at most 5 min earlier. Avoidable = estimated start-up block tokens, moved from 5m "
            "write to read.")),
        "same_project_5m": dict(avoidable(hits(gaps_project, WINDOW_5M, "request-body")), assumption=(
            "As conservative, but the predecessor may be in any session of the same project.")),
        "wider_scenario": dict(wider, assumption=(
            "Two harness changes together: a 1-hour cache TTL (predecessor up to 1 h earlier, same "
            "project) and the brief moved after all shared blocks, so identical post-brief blocks are "
            "shared too. The 1-hour TTL makes every first-request write cost the 1h price, so the net "
            "figure subtracts that. Not a true upper bound: warm spawns without an estimate are left "
            "out, and a 1h cache would also let more spawns read tools+system.")),
        "wider_scenario_startup_only_tokens": avoidable(wide)["tokens"],
        "note": "Tokens move from cache write to cache read; they are not removed.",
    }
    strict = [(gaps_session[id(s)][1], s) for s in hits(gaps_session, WINDOW_5M, "request-body")]
    out["startup_blocks_vs_previous_sibling"] = compare_startup_blocks(all_spawns, spawns, strict)
    return out


# --------------------------------------------------------------------------- start-up blocks, one by one

ROLE_COUNT = 3
ROLE_NAMES = ("rules", "git_status", "attribution")
ROLE_RULE = ("Roles are assigned by position only, and only when the first message has exactly 3 leading "
             "<system-reminder> blocks: 1 = rules (CLAUDE.md files + memory index), 2 = git status, 3 = commit "
             "attribution, the order described in issue #112089. The blocks carry no structural marker (each "
             "is a plain text block) and their sizes overlap, so with fewer or more blocks it is not known "
             "which block is missing or added; those pairs are compared only as a whole (all leading blocks "
             "identical or not). No role is inferred from block text: blocks are compared only by SHA-256 in memory.")
STRICT_PAIRING = ("strict (as in the existing start-up figures): the most recent earlier spawn in the same "
                  "parent session with the same model, tools+system shape, request params and identical "
                  "leading blocks as a whole, whose first response had arrived before this spawn's first "
                  "request, at most 5 min earlier. Leading blocks are identical in every strict pair by "
                  "construction, so this pairing cannot show which block breaks a match.")
LOOSE_PAIRING = ("loose (the issue commenter's): the most recent earlier spawn in the same parent session with "
                 "the same agent type and model whose first response had arrived before this spawn's first "
                 "request, at most 5 min earlier (first request to first request). Tools+system, request params "
                 "and the leading blocks may differ; that is what is counted.")


def loose_sibling_pairs(all_spawns, window=WINDOW_5M):
    """(predecessor, spawn) for in-range spawns under the loose pairing."""
    groups = defaultdict(list)
    for sp in all_spawns:
        if sp["ts"] is not None:
            groups[(sp["_session"], sp["_agent_raw"], sp["model"])].append(sp)
    pairs = []
    for members in groups.values():
        members.sort(key=lambda s: s["ts"])
        for i, sp in enumerate(members):
            if not sp["in_range"]:
                continue
            for cand in reversed(members[:i]):
                done = cand["resp_ts"] if cand["resp_ts"] is not None else cand["ts"]
                if done <= sp["ts"]:
                    if sp["ts"] - cand["ts"] <= window:
                        pairs.append((cand, sp))
                    break
    return pairs


def _compare_pair(a, b):
    """Facts about one (predecessor, spawn) pair. None if either lacks a request body."""
    if a["evidence"] != "request-body" or b["evidence"] != "request-body":
        return None
    ha, hb = a["_block_hashes"], b["_block_hashes"]
    roles = len(ha) == len(hb) == ROLE_COUNT
    f = {"tools_system_same": a["shape_hash"] == b["shape_hash"], "params_same": a["params_sig"] == b["params_sig"],
         "roles_known": roles, "block_count_same": len(ha) == len(hb),
         "all_same": bool(hb) and ha == hb}
    for i, name in enumerate(ROLE_NAMES):
        f[name + "_same"] = roles and ha[i] == hb[i]
    f["prefix_before_messages_same"] = f["tools_system_same"] and f["params_same"]
    return f


def _avoid_tokens(pairs_tokens, already):
    """pairs_tokens: [(spawn, tokens or None)] -> tokens, list-price dollars (5m write - read)."""
    tokens, usd, unpriced, with_est = 0, 0.0, 0, 0
    for s, t in pairs_tokens:
        if t is None:
            continue
        with_est += 1
        tokens += t
        p = price_for(s["pkey"], 0)
        if p is None:
            unpriced += t
        else:
            usd += t * (p[P_W5] - p[P_READ]) / 1e6
    if with_est == 0:
        return {"pairs": len(pairs_tokens) + already, "pairs_with_estimate": 0, "tokens": "n/a", "usd": "n/a",
                "already_cached": already}
    return {"pairs": len(pairs_tokens) + already, "pairs_with_estimate": with_est, "tokens": tokens,
            "usd": _money(usd), "unpriced_tokens": unpriced, "already_cached": already}


def _pairing_report(pairs, definition):
    rows = defaultdict(Counter)
    before, after, before3 = [], [], []
    already_b = already_a = 0
    for a, b in pairs:
        f = _compare_pair(a, b)
        for key in (b["agent_type"], "all"):
            r = rows[key]
            r["pairs"] += 1
            if f is None:
                r["without_request_bodies"] += 1
                continue
            r["with_request_bodies"] += 1
            r["tools_system_differ"] += not f["tools_system_same"]
            r["params_differ"] += not f["params_same"]
            r["block_count_differs"] += not f["block_count_same"]
            r["three_blocks_both"] += f["roles_known"]
            r["other_layout"] += f["block_count_same"] and not f["roles_known"]
            for name in ROLE_NAMES:
                r[name + "_same"] += f[name + "_same"]
            r["all_leading_blocks_same"] += f["all_same"]
            r["all_leading_blocks_same_three_blocks"] += f["all_same"] and f["roles_known"]
        if f is None or not f["prefix_before_messages_same"]:
            continue
        cached = b.get("startup_cached")
        t = b.get("startup_tokens_est")
        if f["all_same"]:
            if cached:
                already_b += 1
            else:
                before.append((b, t))
                if f["roles_known"]:
                    before3.append((b, t))
        if f["rules_same"]:
            if cached:
                already_a += 1
            else:
                nb = b["startup_bytes"]
                after.append((b, round(t * b["startup_block_bytes"][0] / nb) if t is not None and nb else None))
    total = rows["all"]
    return {
        "definition": definition,
        "pairs": total["pairs"],
        "by_agent_type": {k: dict(v) for k, v in sorted(rows.items()) if k != "all"},
        "all_agent_types": dict(total),
        "breakpoint_just_before_brief": dict(_avoid_tokens(before, already_b), assumption=(
            "A cache breakpoint on the last leading block. A pair saves only if tools+system, request params "
            "and every leading block equal the predecessor's (prefix matching). Avoidable = this spawn's "
            "estimated start-up tokens (byte share), moved from 5m write to read; same method as the "
            "existing start-up figures.")),
        "breakpoint_just_before_brief_three_block_pairs_only": dict(_avoid_tokens(before3, 0), assumption=(
            "As above, counting only pairs where both have 3 leading blocks, the same base as the "
            "end-of-rules estimate.")),
        "breakpoint_at_end_of_rules_block": dict(_avoid_tokens(after, already_a), assumption=(
            "A cache breakpoint on the first leading block (rules), assigned only when both have 3 leading "
            "blocks. A pair saves if tools+system, request params and the rules block equal the "
            "predecessor's; git status and attribution may differ. Avoidable = estimated start-up tokens x "
            "the rules block's share of start-up bytes, moved from 5m write to read. Even when every block "
            "is identical it saves only the rules block.")),
    }


def compare_startup_blocks(all_spawns, spawns, strict_pairs):
    """Leading blocks of messages[0] compared one by one with the previous sibling's."""
    out = {"label": "block identity measured (SHA-256 per block, compared in memory, never printed); "
                    "avoidable tokens and dollars estimated",
           "roles_rule": ROLE_RULE,
           "leading_block_counts": dict(Counter(str(s["startup_blocks"]) for s in spawns
                                                if s["evidence"] == "request-body"))}
    if not spawns:
        out["status"] = "n/a (no spawns)"
    elif not any(s["evidence"] == "request-body" for s in spawns):
        out["status"] = "n/a (no request bodies recorded)"
    else:
        out["status"] = "ok"
    out["strict"] = _pairing_report(strict_pairs, STRICT_PAIRING)
    out["loose"] = _pairing_report(loose_sibling_pairs(all_spawns), LOOSE_PAIRING)
    return out


# --------------------------------------------------------------------------- v2: spend

RESUME_GT = "resumed after finishing (hand-back or final reply), gap > TTL"
RESUME_LE = "resumed after finishing (hand-back or final reply), within TTL"
TTL_SWITCH = "cache TTL changed from 5 min to 1 h between requests"
TTL_UNKNOWN = "cause unknown (TTL not recorded)"
MISS_ORDER_NOTE = ("each miss gets the first matching cause in this order: compaction, model changed, "
                   "tools/system changed, cause unknown (no request record, so the TTL is not known), "
                   "resumed after finishing, earlier messages changed, gap > TTL, cache TTL changed from "
                   "5 min to 1 h, unexplained. Causes can overlap, so 'gap > TTL' is a lower bound; see "
                   "'also_gap_over_ttl' per cause.")
MIXING_TTL_RULE = ("per https://platform.claude.com/docs/en/build-with-claude/prompt-caching ('Mixing different "
                   "TTLs'), a hit on a 5-minute entry does not count if a 1-hour cache_control block after it "
                   "is a miss")


def classify_miss(prev, cur, run, is_subagent):
    """Why did this turn not reuse the previous turn's cached prefix?
    Returns (cause, gap_over_ttl). Causes are tried in MISS_ORDER_NOTE order. The TTL is
    known only from a request record; without one, gap_over_ttl is None and no
    TTL-dependent cause is assigned."""
    gap = cur["ts"] - prev["ts"]
    over = gap > prev["ttl"] if prev["has_request"] else None
    if any(prev["ts"] <= c <= cur["ts"] for c in run["compact_ts"]):
        return "compaction", over
    if prev["model"] != cur["model"]:
        return "model changed", over
    ps, cs = (prev["req"] or {}).get("shape"), (cur["req"] or {}).get("shape")
    if ps and cs and ps != cs:
        return "tools/system changed", over
    if not (prev["has_request"] and cur["has_request"]):
        return TTL_UNKNOWN, over
    if is_subagent and prev["key"] in run["finished_keys"]:
        return (RESUME_GT if over else RESUME_LE), over
    appended = cur["req"]["base"] == prev["key"] and cur["req"]["keep"] == run["nmsgs"].get(prev["key"])
    if not appended and not over:
        return "earlier messages changed", over
    if over:
        return "gap > TTL", over
    if prev["ttl"] == 300 and cur["ttl"] == 3600:
        # The 1-hour breakpoints of this request missed, so the 5-minute entry the previous
        # request had just written does not count (MIXING_TTL_RULE).
        return TTL_SWITCH, over
    return "unexplained", over


def _chain_pairs(turns):
    """Consecutive request pairs within the same query source."""
    chains = defaultdict(list)
    for x in turns:
        if x["ts"] is not None:
            chains[(x["req"] or {}).get("qs")].append(x)
    return [pc for ch in chains.values() for pc in zip(ch, ch[1:])]


def _is_miss(prev, cur):
    return prev["prompt"] >= MISS_MIN_PREV_TOKENS and cur["read"] < MISS_READ_FRACTION * prev["prompt"]


def _rewritten(prev, cur):
    return min(max(prev["prompt"] - cur["read"], 0), cur["write_5m"] + cur["write_1h"] + cur["input"])


def analyse_spend(sub_runs_all, parent_runs, bytes_per_token, now=None):
    sub_runs = [(m, r) for m, r in sub_runs_all if m["in_range"]]
    out = {"bytes_per_token_used": round(bytes_per_token, 2), "pricing_note": PRICING_NOTE,
           "prices_source": PRICES_SOURCE}

    # ---- 1. bill
    def source_of(x):
        qs = (x["req"] or {}).get("qs")
        if qs is None:
            return "no request record"
        return {"repl_main_thread": "main thread", "sdk": "Agent SDK"}.get(
            qs, "subagent" if qs.startswith("agent:") else "other")

    def bill_of(turn_groups, by_source=False):
        by_model, phase, sources = {}, {}, {}
        unpriced = Counter()
        for phase_name, turns in turn_groups:
            for x in turns:
                m = by_model.setdefault(x["model"], {"tokens": {t: 0 for t in TOKEN_TYPES},
                                                     "usd": {t: 0.0 for t in TOKEN_TYPES}, "requests": 0})
                m["requests"] += 1
                for t in TOKEN_TYPES:
                    m["tokens"][t] += x[t]
                    if x["cost"]:
                        m["usd"][t] += x["cost"][t]
                if not x["cost"]:
                    unpriced[x["model"]] += x["prompt"] + x["output"]
                for bucket, name in ((phase, phase_name),) + (((sources, source_of(x)),) if by_source else ()):
                    ph = bucket.setdefault(name, {"tokens": 0, "usd": 0.0, "requests": 0})
                    ph["tokens"] += x["prompt"] + x["output"]
                    ph["usd"] += _usd(x)
                    ph["requests"] += 1
        tok = {t: sum(m["tokens"][t] for m in by_model.values()) for t in TOKEN_TYPES}
        usd = {t: _money(sum(m["usd"][t] for m in by_model.values())) for t in TOKEN_TYPES}
        for m in by_model.values():
            m["usd_total"] = _money(sum(m["usd"].values()))
            m["usd"] = {t: _money(v) for t, v in m["usd"].items()}
        for bucket in (phase, sources):
            for v in bucket.values():
                v["usd"] = _money(v["usd"])
        out_ = {"by_model": by_model, "tokens": tok, "usd": usd, "tokens_total": sum(tok.values()),
                "usd_total": _money(sum(usd.values())), "by_phase": phase, "unpriced_tokens": dict(unpriced)}
        if by_source:
            out_["by_request_source"] = sources
        return out_

    sb = bill_of([("first request", [r["turns"][0] for _, r in sub_runs if r["turns"]]),
                  ("later turns", [x for _, r in sub_runs for x in r["turns"][1:]])])
    pb = bill_of([("all", [x for r in parent_runs.values() for x in r["in_range_turns"]])], by_source=True)
    sb["requests_without_response"] = sum(r["unmatched_requests"] for _, r in sub_runs)
    pb["requests_without_response"] = sum(r["unmatched_requests"] for r in parent_runs.values() if r["in_range"])
    tu, tt = sb["usd_total"] + pb["usd_total"], sb["tokens_total"] + pb["tokens_total"]
    out["bill"] = {
        "label": "spend recorded in local transcripts, measured (tokens x list price)",
        "subagents": sb, "parents": pb,
        "subagent_share_of_usd_pct": round(100 * sb["usd_total"] / tu, 1) if tu else None,
        "subagent_share_of_tokens_pct": round(100 * sb["tokens_total"] / tt, 1) if tt else None,
        "not_covered": ("requests with no recorded response (aborted or failed; possibly billed) are "
                        "counted but not priced; compaction summary calls and other side requests that "
                        "leave no record in the transcripts are not included"),
    }
    all_usd = sb["usd_total"]

    # ---- 2. context growth
    per_spawn, by_index = [], defaultdict(list)
    reread_base = reread_growth = 0.0
    for _, run in sub_runs:
        turns = run["turns"]
        if not turns:
            continue
        first_prompt = turns[0]["prompt"]
        per_spawn.append({"turns": len(turns), "usd": sum(_usd(x) for x in turns)})
        for x in turns:
            by_index[_bucket(x["index"], TURN_INDEX_BUCKETS)].append(x["read"])
            if x["index"] > 1 and x["cost"]:
                base = min(x["read"], first_prompt)
                reread_base += x["cost"]["read"] * (base / x["read"] if x["read"] else 0)
                reread_growth += x["cost"]["read"] * ((x["read"] - base) / x["read"] if x["read"] else 0)
    buckets = defaultdict(list)
    for s in per_spawn:
        buckets[_bucket(s["turns"], TURN_BUCKETS)].append(s)
    long_runs = [s for s in per_spawn if s["turns"] > 50]
    out["context_growth"] = {
        "label": "spend, not waste (tokens measured; split of reads estimated)",
        "turns_per_spawn": dist([s["turns"] for s in per_spawn]),
        "cache_read_per_turn_by_turn_index": {k: dist(by_index[k]) for k in sorted(by_index, key=_bucket_order)},
        "cost_by_turn_count": {
            k: {"spawns": len(buckets[k]), "usd": _money(sum(s["usd"] for s in buckets[k])),
                "usd_per_spawn": dist([s["usd"] for s in buckets[k]], 2),
                "share_of_subagent_usd_pct": round(100 * sum(s["usd"] for s in buckets[k]) / all_usd, 1)
                if all_usd else None}
            for k in sorted(buckets, key=_bucket_order)},
        "spawns_over_50_turns": {
            "spawns": len(long_runs), "of_spawns": len(per_spawn),
            "share_of_subagent_usd_pct": round(100 * sum(s["usd"] for s in long_runs) / all_usd, 1)
            if all_usd else None},
        "rereading_usd": {
            "later_turn_cache_reads_total": _money(reread_base + reread_growth),
            "of_which_first_request_prefix": _money(reread_base),
            "of_which_accumulated_context": _money(reread_growth),
            "share_of_subagent_usd_pct": round(100 * (reread_base + reread_growth) / all_usd, 1)
            if all_usd else None},
    }

    # ---- 3. mid-run misses
    def misses_for(runs, is_subagent, turn_key):
        rows = []
        for run in runs:
            first_prompt = run[turn_key][0]["prompt"] if run[turn_key] else 0
            by_cur = {}
            for prev, cur in _chain_pairs(run[turn_key]):
                if not _is_miss(prev, cur):
                    continue
                rew = _rewritten(prev, cur)
                p = price_for(cur["pkey"], cur["prompt"])
                extra = spend = wprice = None
                if p is not None:
                    wprice = p[P_W1H] if cur["write_1h"] > cur["write_5m"] else p[P_W5]
                    extra = rew * (wprice - p[P_READ]) / 1e6
                if p is not None and cur["cost"]:
                    mult = 1.1 if cur.get("geo") == "us" else 1.0
                    # What the re-written tokens cost on this request (never more than its writes + input).
                    spend = min(rew * wprice * mult / 1e6,
                                cur["cost"]["input"] + cur["cost"]["write_5m"] + cur["cost"]["write_1h"])
                cls, over = classify_miss(prev, cur, run, is_subagent)
                comp = [c for c in run["compact_ts"] if prev["ts"] <= c <= cur["ts"]]
                before = by_cur.get(id(prev))     # the miss on the request just before this one, if any
                ver = cur.get("version")
                row = {"cls": cls, "over": over, "gap": cur["ts"] - prev["ts"], "tokens": rew, "usd": extra,
                       "who": "subagent" if is_subagent else "parent", "spend": spend, "wprice": wprice,
                       "prev_prompt": prev["prompt"], "first_prompt": first_prompt, "read": cur["read"],
                       "source": source_of(cur),
                       "compact_after_s": (comp[0] - prev["ts"]) if comp else None,
                       "after_expired_or_compaction": bool(before and (before["over"] or
                                                                       before["cls"] == "compaction")),
                       "version": ver if isinstance(ver, str) and SAFE_VERSION_RE.match(ver) else "other"}
                by_cur[id(cur)] = row
                rows.append(row)
        miss_rows.extend(rows)
        by = defaultdict(list)
        for r in rows:
            by[r["cls"]].append(r)
        return {"count": len(rows), "rewritten_tokens": sum(r["tokens"] for r in rows),
                "extra_usd_vs_cache_read": _money(sum(r["usd"] or 0 for r in rows)),
                "unpriced_misses": sum(1 for r in rows if r["usd"] is None),
                "misses_with_gap_over_ttl_any_cause": sum(1 for r in rows if r["over"]),
                "by_cause": {k: {"count": len(v), "rewritten_tokens": sum(r["tokens"] for r in v),
                                 "extra_usd_vs_cache_read": _money(sum(r["usd"] or 0 for r in v)),
                                 "also_gap_over_ttl": sum(1 for r in v if r["over"]),
                                 "gap_seconds": dist([r["gap"] for r in v]),
                                 "gap_hours_median": round(statistics.median([r["gap"] for r in v]) / 3600, 1)}
                             for k, v in sorted(by.items(), key=lambda kv: -len(kv[1]))}}

    miss_rows = []
    for _, run in sub_runs:
        run["all_turns"] = run["turns"]
    sub_miss = misses_for([r for _, r in sub_runs], True, "all_turns")

    # Options. A miss "removable by TTL" is a same-model, non-compaction miss whose gap exceeds
    # the 5-minute TTL but not one hour.
    saved = extra_cost = 0.0
    fin_saved = fin_extra = 0.0
    resumes_1h = resumes_gt_ttl = 0
    resume_usd = resume_tokens = 0.0
    for _, run in sub_runs:
        removed_rew = {}
        for prev, cur in _chain_pairs(run["turns"]):
            gap = cur["ts"] - prev["ts"]
            if not _is_miss(prev, cur) or prev["model"] != cur["model"] \
                    or any(prev["ts"] <= c <= cur["ts"] for c in run["compact_ts"]):
                continue
            p = price_for(cur["pkey"], cur["prompt"])
            if not p:
                continue
            rew = _rewritten(prev, cur)
            if 300 < gap <= 3600:
                saved += rew * (p[P_W5] - p[P_READ]) / 1e6
                removed_rew[cur["key"]] = rew
            if prev["key"] in run["finished_keys"] and gap > 300:
                resumes_gt_ttl += 1
                resume_tokens += rew
                resume_usd += rew * (p[P_W5] - p[P_READ]) / 1e6
                if gap <= 3600:
                    resumes_1h += 1
                    fin_saved += rew * (p[P_W5] - p[P_READ]) / 1e6
        for x in run["turns"]:
            p = price_for(x["pkey"], x["prompt"])
            if not p or not x["cost"]:
                continue
            # Under a 1h TTL, tokens re-written by a removed miss become reads (counted in
            # 'saved'), so they carry no 1h write premium.
            still_written = max(x["write_5m"] - removed_rew.get(x["key"], 0), 0)
            extra_cost += still_written * (p[P_W1H] - p[P_W5]) / 1e6
            if x["key"] in run["finished_keys"]:
                # Per the docs' TTL-mixing rule, a 5m hit before a missed 1h breakpoint does not
                # count, so the whole prompt is billed as a 1h write.
                fin_extra += x["prompt"] * p[P_W1H] / 1e6 - (
                    x["cost"]["read"] + x["cost"]["write_5m"] + x["cost"]["write_1h"] + x["cost"]["input"])
    sub_miss["options"] = {
        "resume_within_5_min": {
            "label": "estimated; user habit",
            "resumes_after_ttl": resumes_gt_ttl, "tokens_rewritten": round(resume_tokens),
            "usd_avoidable": _money(resume_usd),
            "share_of_subagent_usd_pct": round(100 * resume_usd / all_usd, 1) if all_usd else None,
            "assumption": ("resuming within 5 min would have read the context from cache. Starting a fresh "
                           "subagent instead avoids only part: it pays its own first-request write and "
                           "loses the context")},
        "one_hour_ttl_for_all_subagent_writes": {
            "label": "estimated; harness change",
            "usd_saved_on_misses_with_gap_5m_to_1h": _money(saved),
            "usd_extra_1h_premium_on_remaining_writes": _money(extra_cost),
            "net_usd": _money(saved - extra_cost)},
        "one_hour_ttl_on_finishing_request_only": {
            "label": "estimated; harness change; a net loss",
            "resumes_5m_to_1h": resumes_1h, "usd_saved": _money(fin_saved),
            "usd_extra": _money(fin_extra), "net_usd": _money(fin_saved - fin_extra),
            "assumption": ("the finishing request's whole prompt is billed as a 1-hour write: per "
                           "https://platform.claude.com/docs/en/build-with-claude/prompt-caching "
                           "('Mixing different TTLs'), a hit on a 5-minute entry does not count if a "
                           "1-hour cache_control block after it is a miss, and no subagent request here "
                           "has an earlier 1-hour entry")},
    }
    out["mid_run_misses"] = {
        "label": "counts and tokens measured; causes inferred from records; dollars = extra over a cache read",
        "rule": ("turn n>1 (same query source) whose cache read is below %d%% of turn n-1's prompt "
                 "(prompt >= %d tokens); re-written = previous prompt minus this read, capped at this "
                 "turn's writes + input" % (int(MISS_READ_FRACTION * 100), MISS_MIN_PREV_TOKENS)),
        "cause_order": MISS_ORDER_NOTE,
        "subagents": sub_miss,
        "parents": misses_for(list(parent_runs.values()), False, "in_range_turns"),
    }
    out["_miss_rows"] = miss_rows          # in memory only; removed before output

    # ---- 4. hand-back ratio
    rep_tok, sp_tok, sp_usd, ratio = [], [], [], []
    for _, run in sub_runs:
        if not run["turns"] or not run["handbacks"]:
            continue
        rt = max(sum(h["bytes"] for h in run["handbacks"]) / bytes_per_token, 1.0)
        st = sum(x["prompt"] + x["output"] for x in run["turns"])
        rep_tok.append(rt)
        sp_tok.append(st)
        sp_usd.append(sum(_usd(x) for x in run["turns"]))
        ratio.append(st / rt)
    out["hand_back"] = {
        "label": "spend, not waste (spend measured; report tokens estimated from bytes)",
        "spawns_with_report": len(ratio), "report_tokens_est": dist(rep_tok),
        "spawn_tokens": dist(sp_tok), "spawn_usd": dist(sp_usd, 2),
        "spawn_tokens_per_report_token": dist(ratio),
        "note": ("counts every spawn that handed back at least once, including one that was resumed "
                 "and is still running; the endings section classifies spawns by their last state"),
    }

    # ---- 5. duplicate reads
    def read_cost(run, r):
        if r["bytes"] is None:
            return 0.0, 0.0
        tok = r["bytes"] / bytes_per_token
        later = [x for x in run["turns"] if r["ts"] is not None and x["ts"] is not None and x["ts"] > r["ts"]]
        if not later:
            return tok, 0.0
        p = price_for(later[0]["pkey"], later[0]["prompt"])
        return tok, (tok * (p[P_W5] + p[P_READ] * (len(later) - 1)) / 1e6 if p else 0.0)

    def overlap(a, b):
        inf = float("inf")
        return a["start"] < (b["end"] or inf) and b["start"] < (a["end"] or inf)

    def tally():
        return {"reads": 0, "tokens": 0.0, "usd": 0.0, "whole_file": 0, "partial": 0,
                "same_file_other_range_not_counted": 0}

    def add(d, run, r, other):
        tok, c = read_cost(run, r)
        d["reads"] += 1
        d["tokens"] += tok
        d["usd"] += c
        d["partial" if (r["partial"] or other["partial"]) else "whole_file"] += 1

    def own_reread(run, r):
        return any(q is not r and q["path"] == r["path"] and q["ts"] is not None and r["ts"] is not None
                   and q["ts"] < r["ts"] and overlap(q, r) for q in run["reads"])

    par_hits, sib = tally(), tally()
    for meta, run in sub_runs:
        parent = parent_runs.get(meta["_session"])
        start = run["turns"][0]["ts"] if run["turns"] else None
        if parent is None or start is None:
            continue
        before = [q for q in parent["reads"] if q["ts"] is not None and q["ts"] < start]
        for r in run["reads"]:
            same = [q for q in before if q["path"] == r["path"]]
            if not same or own_reread(run, r):
                continue
            hit = next((q for q in same if overlap(q, r)), None)
            if hit is None:
                par_hits["same_file_other_range_not_counted"] += 1
            else:
                add(par_hits, run, r, hit)
    by_session = defaultdict(list)
    for meta, run in sub_runs_all:
        for r in run["reads"]:
            if r["ts"] is not None:
                by_session[meta["_session"]].append((r["ts"], id(run), r, meta, run))
    for reads in by_session.values():
        reads.sort(key=lambda t: t[0])
        for i, (t, rid, r, meta, run) in enumerate(reads):
            if not meta["in_range"] or own_reread(run, r):
                continue
            earlier = [q for (tq, qid, q, _, _) in reads[:i] if qid != rid and tq < t and q["path"] == r["path"]]
            if not earlier:
                continue
            hit = next((q for q in earlier if overlap(q, r)), None)
            if hit is None:
                sib["same_file_other_range_not_counted"] += 1
            else:
                add(sib, run, r, hit)
    for d in (par_hits, sib):
        d["tokens"], d["usd"] = round(d["tokens"]), _money(d["usd"])
    out["duplicate_reads"] = {
        "label": ("spend, estimated; not shown to be avoidable (passing the content down also costs "
                  "tokens). Read tool calls only, compared by SHA-256 of the path and by line range "
                  "(offset/limit): a read counts as a duplicate only if its range overlaps an earlier "
                  "read by the parent (before the spawn) or by another sibling (earlier read time). "
                  "Shell reads (cat, grep) are not covered"),
        "subagent_read_calls": sum(len(r["reads"]) for _, r in sub_runs),
        "subagent_read_calls_with_offset_or_limit": sum(1 for _, r in sub_runs for q in r["reads"] if q["partial"]),
        "already_read_by_parent_before_spawn": par_hits,
        "already_read_by_an_earlier_sibling": sib,
        "cost_model": ("result tokens written once to cache at the 5m price, then read on every later "
                       "turn of that spawn"),
    }

    # ---- 6. endings
    now = now if now is not None else datetime.now(timezone.utc).timestamp()
    status = {}
    for run in parent_runs.values():
        status.update(run["notif_status"])
    ends = defaultdict(list)
    no_usage = 0
    for meta, run in sub_runs:
        if not run["turns"]:
            no_usage += 1  # not a spawn in the counts above (no recorded request)
            continue
        last = run["last"]
        recent = bool(run["turns"]) and run["turns"][-1]["ts"] is not None and now - run["turns"][-1]["ts"] < 900
        if recent and run["end_key"] not in run["finished_keys"]:
            kind = "no report yet: active in the last 15 min (probably still running)"
        elif run["handbacks"]:
            kind = "hand-back"
            if run["end_key"] not in run["handback_keys"] and last and "tool_use" in last["kinds"]:
                kind = "hand-back, then resumed and ended without one"
        elif last and last["stop"] == "end_turn" and last["text_bytes"] > 0:
            kind = "final text (no hand-back tool)"
        elif run["api_error"]:
            kind = "no report: API error"
        else:
            kind = "no report: stopped mid-task"
        ends[kind].append((meta, run))
    out["endings"] = {
        "label": "spend, measured; ending kind inferred from the last records",
        "by_kind": {k: {"spawns": len(v),
                        "usd": _money(sum(_usd(x) for _, r in v for x in r["turns"])),
                        "tokens": sum(x["prompt"] + x["output"] for _, r in v for x in r["turns"]),
                        "parent_notification_status": dict(Counter(status.get(m["agent_id"], "none seen")
                                                                   for m, _ in v))}
                    for k, v in sorted(ends.items())},
        "subagent_files_without_usage_not_listed": no_usage,
    }
    return out


# --------------------------------------------------------------------------- parent sessions

def _pct(a, b):
    return round(100.0 * a / b, 1) if b else None


def _gap_bucket(hours):
    for lo, hi, label in GAP_HOUR_BUCKETS:
        if hours >= lo and (hi is None or hours < hi):
            return label
    return GAP_HOUR_BUCKETS[0][2]


def analyse_parents(parent_runs, miss_rows):
    """Parent sessions at the depth subagents get: context growth, longest sessions,
    expired-cache returns by gap, and what the 1-hour cache TTL costs and saves."""
    runs = [r for r in parent_runs.values() if r["in_range"] and r["turns"]]
    sessions, by_index = [], defaultdict(list)
    base = growth = 0.0
    premium = saved = 0.0
    returns_5_60 = 0
    for run in runs:
        turns = run["turns"]
        first = turns[0]["prompt"]
        sessions.append({"turns": len(turns), "usd": sum(_usd(x) for x in turns)})
        for x in turns:
            by_index[_bucket(x["index"], PARENT_INDEX_BUCKETS)].append(x["read"])
            if x["index"] > 1 and x["cost"] and x["read"]:
                b = min(x["read"], first)
                base += x["cost"]["read"] * b / x["read"]
                growth += x["cost"]["read"] * (x["read"] - b) / x["read"]
            p = price_for(x["pkey"], x["prompt"])
            if p and x["cost"]:
                premium += x["write_1h"] * (p[P_W1H] - p[P_W5]) / 1e6
        for prev, cur in _chain_pairs(turns):
            gap = cur["ts"] - prev["ts"]
            p = price_for(cur["pkey"], cur["prompt"])
            if p and cur["cost"] and 300 < gap <= 3600 and prev["ttl"] == 3600 and not _is_miss(prev, cur):
                returns_5_60 += 1
                saved += cur["read"] * (p[P_W5] - p[P_READ]) / 1e6
    total = sum(s["usd"] for s in sessions)
    buckets = defaultdict(list)
    for s in sessions:
        buckets[_bucket(s["turns"], PARENT_TURN_BUCKETS)].append(s)
    k = -(-len(sessions) // 10)
    longest = sorted(sessions, key=lambda s: -s["turns"])[:k]
    over = [r for r in miss_rows if r["who"] == "parent" and r["over"]]
    gaps = defaultdict(list)
    for r in over:
        gaps[_gap_bucket(r["gap"] / 3600.0)].append(r)
    gap_order = [label for _, _, label in GAP_HOUR_BUCKETS]
    comp = [r for r in over if r["cls"] == "compaction"]
    ttl_counts = Counter("not recorded" if not x["has_request"] else ("1 h" if x["ttl"] == 3600 else "5 min")
                         for run in runs for x in run["turns"])
    has_1h = any(x["write_1h"] for run in runs for x in run["turns"])
    na_1h = "n/a (no 1-hour cache writes recorded in parent sessions)"
    return {
        "label": "spend, not waste (tokens and dollars measured; split of reads estimated)",
        "sessions": len(sessions),
        "turns_per_session": dist([s["turns"] for s in sessions]),
        "cache_read_per_turn_by_turn_index": {k_: dist(by_index[k_]) for k_ in sorted(by_index, key=_bucket_order)},
        "cost_by_turn_count": {
            k_: {"sessions": len(buckets[k_]), "usd": _money(sum(s["usd"] for s in buckets[k_])),
                 "usd_per_session": dist([s["usd"] for s in buckets[k_]], 2),
                 "share_of_parent_usd_pct": _pct(sum(s["usd"] for s in buckets[k_]), total)}
            for k_ in sorted(buckets, key=_bucket_order)},
        "longest_tenth_of_sessions": {
            "sessions": len(longest), "of_sessions": len(sessions),
            "min_turns": min(s["turns"] for s in longest) if longest else None,
            "share_of_parent_usd_pct": _pct(sum(s["usd"] for s in longest), total)},
        "rereading_usd": {
            "later_turn_cache_reads_total": _money(base + growth),
            "of_which_first_request_prefix": _money(base),
            "of_which_accumulated_context": _money(growth),
            "share_of_parent_usd_pct": _pct(base + growth, total)},
        "returns_after_cache_expired_by_gap": {
            "label": "misses with a gap longer than the TTL, any cause; measured",
            "count": len(over),
            "by_gap": {g: {"misses": len(gaps[g]), "tokens_rewritten": sum(r["tokens"] for r in gaps[g]),
                           "usd_spent": _money(sum(r["spend"] or 0 for r in gaps[g]))}
                       for g in gap_order},
            "gap_hours": dist([r["gap"] / 3600.0 for r in over], 1),
            "context_tokens_before_return": dist([r["prev_prompt"] for r in over]),
            "tokens_rewritten_at_return": dist([r["tokens"] for r in over]),
            "tokens_read_from_cache_at_return": dist([r["read"] for r in over]),
            "of_which_compaction_in_the_gap": {
                "count": len(comp), "usd_spent": _money(sum(r["spend"] or 0 for r in comp)),
                "tokens_rewritten": dist([r["tokens"] for r in comp]),
                "compaction_minutes_after_previous_request": dist(
                    [r["compact_after_s"] / 60.0 for r in comp if r["compact_after_s"] is not None], 1),
                "note": ("Claude Code compacted the session during the gap (it can compact an idle session on "
                         "the 1-hour TTL, per https://code.claude.com/docs/en/prompt-caching); the return then "
                         "wrote only the compacted context. The compaction summary requests themselves are not "
                         "recorded and not counted")},
        },
        "cache_ttl_on_parent_requests": dict(ttl_counts),
        "one_hour_cache_ttl": {
            "label": ("estimated; the harness default for the main conversation on a subscription within plan "
                      "usage (per https://code.claude.com/docs/en/prompt-caching, 'Which TTL each request gets')"),
            "usd_1h_write_premium_paid": _money(premium) if has_1h else na_1h,
            "returns_after_5_to_60_min_that_read_the_cache": returns_5_60 if has_1h else na_1h,
            "usd_saved_on_those_returns": _money(saved) if has_1h else na_1h,
            "net_usd": _money(saved - premium) if has_1h else na_1h,
            "assumption": ("with a 5-minute TTL, every cache read on a request 5-60 min after the previous one "
                           "would have been a 5-minute write instead (an upper bound: part of the prefix may "
                           "still have been cached by another session); every 1-hour write would have cost the "
                           "5-minute price"),
        },
    }


# --------------------------------------------------------------------------- what fills the context

FILL_START = "start-up context (system prompt, tools, CLAUDE.md, first message)"
FILL_AFTER = "context carried over after compaction or a rewrite (summary + start-up)"
FILL_OUTPUT = "model output (replies, tool calls, thinking)"
FILL_REST = "not attributed (byte-to-token shortfall, images, content not in the transcript)"
FILL_CAL_MIN_BYTES = 2000
FILL_CAL_MIN_PAIRS = 30


def analyse_context_fill(runs, bytes_per_token):
    """Which sources make up the prompt of every request (main chain of each session or spawn).

    Each request's prompt is split into the start-up context and what was added since,
    turn by turn: the measured growth between two requests is attributed to the previous
    request's output tokens (measured) and to content recorded in between (tool results,
    attachments, prompts; bytes / bytes-per-token, estimated). If the attributed total
    exceeds the measured growth it is scaled down to it; a shortfall is 'not attributed'.
    Compaction (or a shrinking prompt) restarts the split."""
    comp_tot, growth_tot = Counter(), Counter()
    raw_attr = measured = 0.0
    covered = total_turns = images = 0
    chains_ = []
    for run, turns in runs:
        if not turns:
            continue
        total_turns += len(turns)
        images += run["fill_images"]
        chains = defaultdict(list)
        for x in turns:
            if x["ts"] is not None:
                chains[(x["req"] or {}).get("qs")].append(x)
        if not chains:
            continue
        chain = max(chains.values(), key=len)
        covered += len(chain)
        fts = [f[0] for f in run["fill"]]
        pairs = []
        for prev, cur in zip(chain, chain[1:]):
            delta = cur["prompt"] - prev["prompt"]
            reset = delta < 0 or any(prev["ts"] <= c <= cur["ts"] for c in run["compact_ts"])
            raw = Counter()
            if not reset:
                for _, key, n in run["fill"][bisect.bisect_right(fts, prev["ts"]):bisect.bisect_right(fts, cur["ts"])]:
                    raw[key] += n
            pairs.append((prev, cur, delta, reset, raw))
        chains_.append((chain, pairs))
    # Bytes per token per source, calibrated on request pairs whose added content came from one source
    # only: (growth - previous output) tokens against the bytes recorded. Too few pairs: the global ratio.
    per_src, carry = defaultdict(list), []
    for _, pairs in chains_:
        for prev, cur, delta, reset, raw in pairs:
            if reset:
                continue
            b = sum(raw.values())
            rest = delta - prev["output"]
            if len(raw) == 1 and b >= FILL_CAL_MIN_BYTES and rest > 0:
                per_src[next(iter(raw))].append(b / rest)
            if b < 200 and prev["output"] >= 200:
                carry.append(delta / prev["output"])
    bpt = {k: statistics.median(v) for k, v in per_src.items() if len(v) >= FILL_CAL_MIN_PAIRS}
    for chain, pairs in chains_:
        comp = Counter({FILL_START: chain[0]["prompt"]})
        comp_tot.update(comp)
        for prev, cur, delta, reset, raw in pairs:
            if reset:
                comp = Counter({FILL_AFTER: cur["prompt"]})
            else:
                add = Counter({k: n / bpt.get(k, bytes_per_token) for k, n in raw.items()})
                out_t = float(prev["output"])
                raw = out_t + sum(add.values())
                raw_attr += raw
                measured += delta
                rest = 0.0
                if raw > delta:
                    f = delta / raw
                    add = Counter({k: v * f for k, v in add.items()})
                    out_t *= f
                else:
                    rest = delta - raw
                add[FILL_OUTPUT] += out_t
                add[FILL_REST] += rest
                comp.update(add)
                growth_tot.update(add)
            comp_tot.update(comp)
    # Names: built-in tools as they are; MCP and custom tools as placeholders ranked by size.
    labels, n_mcp, n_other = {}, 0, 0
    for key in sorted(comp_tot, key=lambda k: -comp_tot[k]):
        if isinstance(key, str):
            labels[key] = key
        elif key[0] == "tool":
            name = key[1]
            if name in BUILTIN_TOOLS:
                labels[key] = "tool results: " + name
            elif not name:
                labels[key] = "tool results: unknown tool"
            elif name.startswith("mcp__"):
                n_mcp += 1
                labels[key] = "tool results: mcp-tool-%d" % n_mcp
            else:
                n_other += 1
                labels[key] = "tool results: other-tool-%d" % n_other
        else:
            labels[key] = key[0]
    all_in, all_growth = sum(comp_tot.values()), sum(growth_tot.values())
    merged_in, merged_growth = Counter(), Counter()
    for k, v in comp_tot.items():
        merged_in[labels[k]] += v
    for k, v in growth_tot.items():
        merged_growth[labels.get(k, k if isinstance(k, str) else "other")] += v
    tools_in = sum(v for k, v in merged_in.items() if k.startswith("tool results"))
    return {
        "label": ("estimated, by tokens (not dollars): measured prompt growth between requests, attributed to "
                  "the previous output (measured tokens) and to the content recorded in between (bytes / bytes "
                  "per token, calibrated per source where possible)"),
        "bytes_per_token": {
            "global": round(bytes_per_token, 2),
            "calibrated_sources": {labels[k]: {"bytes_per_token": round(v, 2), "pairs": len(per_src[k])}
                                   for k, v in sorted(bpt.items(), key=lambda kv: -comp_tot.get(kv[0], 0))
                                   if k in labels},
            "rule": ("per source: median of bytes / (growth - previous output tokens) over request pairs whose "
                     "added content came from that source only (at least %d bytes), when there are at least %d "
                     "such pairs; other sources use the global ratio" % (FILL_CAL_MIN_BYTES, FILL_CAL_MIN_PAIRS)),
        },
        "output_carried_into_next_prompt": {
            "median_growth_per_output_token": round(statistics.median(carry), 2) if carry else "n/a (no pairs)",
            "pairs": len(carry),
            "note": ("growth / previous output tokens on request pairs with almost nothing else added (under 200 "
                     "bytes, output 200 tokens or more). Under 1 would mean part of the output (e.g. thinking) is "
                     "not carried into later prompts; output is attributed in full, scaled down only when the "
                     "attributed total exceeds the measured growth"),
        },
        "requests_covered": covered, "requests_total": total_turns,
        "prompt_tokens_covered": round(all_in),
        "check_attributed_over_measured_growth": round(raw_attr / measured, 2) if measured else None,
        "images_and_documents_not_sized": images,
        "tool_results_share_of_input_pct": _pct(tools_in, all_in),
        "sources": [{"source": k, "share_of_input_pct": _pct(v, all_in),
                     "share_of_growth_pct": _pct(merged_growth.get(k, 0), all_growth),
                     "tokens_added": round(merged_growth.get(k, 0))}
                    for k, v in sorted(merged_in.items(), key=lambda kv: -kv[1])],
        "how_to_read": ("share_of_input = share of all prompt tokens sent across the covered requests, so "
                        "content added early in a long session weighs more; share_of_growth = share of the "
                        "tokens added after the start-up context"),
    }


# --------------------------------------------------------------------------- the ranked summary

ITEM_TEXT = {
    "reads": ("Re-reading the conversation on every request (cache reads)", "ordinary work",
              "Each request sends the whole conversation again; the cached part is billed at the cache-read "
              "rate. It grows with session length.", None, None),
    "output": ("Model output: replies, tool calls and thinking", "ordinary work",
               "Output tokens of every request.", None, None),
    "writes": ("Writing new content to the cache (and uncached input)", "ordinary work",
               "Each request writes what was added since the previous one. Measured writes less the "
               "re-writes and start-up writes listed as separate items.", None, None),
    "returned_after_expiry": (
        "Returning to a session after its cache expired", "avoidable",
        "The first request after a gap longer than the cache TTL recorded on the previous request ({ttl}) "
        "writes the context again, except the part still cached (e.g. the system prompt), whatever else "
        "changed.",
        "Start a fresh session (/clear) instead of continuing, when the old context is not needed.",
        "Returning request only: the tokens it re-wrote minus what a fresh session's first request would "
        "have written (this session's first prompt minus the cache read on the return). Assumes the old "
        "context was not needed later. A fresh session would also avoid later re-reads of the old context, "
        "which are not counted, so this is not the whole saving of /clear. Compacting instead does not avoid "
        "it: after a break the summary request reads the history uncached (Claude Code prompt-caching docs)."),
    "subagent_resumed_after_expiry": (
        "Resuming a finished subagent after its 5-min cache expired", "avoidable",
        "A subagent that had handed back (or ended its reply) was sent more work after more than 5 "
        "minutes, so its context was written again.",
        "Resume within 5 minutes of the hand-back (coordinator habit).",
        "Resuming within 5 minutes would have read the context from cache. Starting a fresh subagent "
        "instead pays its own first-request write and loses the context."),
    "subagent_long_wait": (
        "Subagent cache expired mid-run (a wait of more than 5 min)", "ordinary work",
        "A subagent's next request came more than 5 minutes after the previous one, e.g. after a long "
        "tool call.", None, None),
    "tools_changed": (
        "Tool list or system prompt changed mid-session", "avoidable",
        "The request's tools+system shape changed while the cache was warm (e.g. an MCP server "
        "connected, a plugin or deny rule changed, or an Agent SDK caller changed its options).",
        "Keep tools and system prompt fixed within a session (user, Agent SDK caller or harness).",
        "The change was not needed for the work; then the request would have read the cache."),
    "model_changed": (
        "Model switched mid-session", "avoidable",
        "Each model has its own cache, so the first request on the new model writes the whole context.",
        "Switch models at the start of a session or after a break, not mid-task.",
        "The switch could have waited; then the request would have read the cache."),
    "ttl_switch": (
        "Cache TTL changed between two requests seconds apart", "avoidable",
        "One request wrote the context with a 5-minute TTL; the next, seconds later, used 1-hour cache "
        "breakpoints, which missed, and " + MIXING_TTL_RULE + ", so the context was written twice.",
        "Harness change: use the same TTL on consecutive requests of a conversation.",
        "With one TTL the second request would have read what the first had just written."),
    "compaction": (
        "Cache rebuilt after compaction", "ordinary work",
        "Compaction replaces the history with a summary, so the next request writes the shorter "
        "context. The summary request itself is not recorded and not counted.", None, None),
    "earlier_changed": (
        "Earlier messages changed (e.g. rewind, images or tool results removed)", "ordinary work",
        "The request did not extend the previous one; the cause is not identified further. Not "
        "counted as avoidable.", None, None),
    "ttl_unknown": (
        "Cache miss, cause unknown (TTL not recorded)", "ordinary work",
        "This request or the one before has no request record, so the cache TTL is not known and no "
        "TTL-dependent cause is assigned. Not counted as avoidable.", None, None),
    "unexplained": (
        "Cache miss with no identified cause", "ordinary work",
        "No compaction, model, tools, TTL or gap explains it. Not counted as avoidable.", None, None),
    "startup_rewrite": (
        "Subagent start-up context written again on each spawn (issue #112089)", "avoidable",
        "Every spawn writes the same start-up blocks (CLAUDE.md, memory index, git status) again, "
        "because no cache breakpoint ends them.",
        "Harness change: a cache breakpoint after the start-up blocks.",
        "Only spawns whose identical predecessor in the same session had its first response back and "
        "started at most 5 min earlier; the start-up tokens move from a 5-min write to a read."),
}


def _summary_group(r):
    if r["who"] == "parent" and r["over"]:
        return "returned_after_expiry"
    if r["who"] == "subagent" and r["cls"] == RESUME_GT:
        return "subagent_resumed_after_expiry"
    if r["over"]:
        return "subagent_long_wait"
    return {"tools/system changed": "tools_changed", "model changed": "model_changed", TTL_SWITCH: "ttl_switch",
            "compaction": "compaction", "earlier messages changed": "earlier_changed",
            TTL_UNKNOWN: "ttl_unknown"}.get(r["cls"], "unexplained")


def build_summary(r, miss_rows, parent_runs, sub_runs):
    b = r["spend"]["bill"]
    sb, pb = b["subagents"], b["parents"]
    total = sb["usd_total"] + pb["usd_total"]
    out = {"label": "spend recorded in local transcripts; dollars = API list prices, a proxy for usage"}
    times = [x["ts"] for run in parent_runs.values() for x in run["in_range_turns"] if x["ts"] is not None] + \
        [x["ts"] for m, run in sub_runs if m["in_range"] for x in run["turns"] if x["ts"] is not None]
    unpriced = sum(sb["unpriced_tokens"].values()) + sum(pb["unpriced_tokens"].values())
    out["total"] = {
        "usd": _money(total), "tokens": sb["tokens_total"] + pb["tokens_total"],
        "requests": sum(v["requests"] for v in sb["by_model"].values()) +
        sum(v["requests"] for v in pb["by_model"].values()),
        "parent_sessions": sum(1 for run in parent_runs.values() if run["in_range_turns"]),
        "subagent_spawns": r["spawns"]["count"],
        "first_date_utc": utc_date(min(times)) if times else None,
        "last_date_utc": utc_date(max(times)) if times else None,
        "unpriced_tokens": unpriced,
        "requests_without_response": sb["requests_without_response"] + pb["requests_without_response"],
    }
    out["split"] = {"parent_sessions": {"usd": pb["usd_total"], "pct": _pct(pb["usd_total"], total)},
                    "subagents": {"usd": sb["usd_total"], "pct": _pct(sb["usd_total"], total)}}

    groups = defaultdict(list)
    for row in miss_rows:
        groups[_summary_group(row)].append(row)
    items = []

    ttl = r["parents"]["cache_ttl_on_parent_requests"]
    ttl_text = "here: " + ", ".join("%s on %s" % (k, _plural(v, "parent request"))
                                    for k, v in sorted(ttl.items(), key=lambda kv: -kv[1])) if ttl else "n/a"

    def item(key, usd, tokens=None, count=None, avoidable=None, measure="measured", **extra):
        title, kind, how, by, assumption = ITEM_TEXT[key]
        how = how.replace("{ttl}", ttl_text)
        d = {"key": key, "item": title, "usd": _money(usd), "pct_of_total": _pct(usd, total), "tokens": tokens,
             "count": count, "kind": kind, "measure": measure, "how_it_arises": how}
        if kind == "avoidable":
            d.update({"avoidable_usd": avoidable if isinstance(avoidable, str) else _money(avoidable),
                      "avoidable_measure": "estimated", "avoided_by": by, "assumption": assumption})
        d.update(extra)
        items.append(d)

    miss_spend = sum(row["spend"] or 0 for row in miss_rows)
    a = r["avoidable_startup_writes"]
    st_usd = a.get("startup_write_usd_est", 0.0)
    writes_in = sum(x["usd"][t] for x in (sb, pb) for t in ("input", "write_5m", "write_1h"))
    item("reads", sb["usd"]["read"] + pb["usd"]["read"], sb["tokens"]["read"] + pb["tokens"]["read"],
         parents_usd=pb["usd"]["read"], subagents_usd=sb["usd"]["read"])
    item("output", sb["usd"]["output"] + pb["usd"]["output"], sb["tokens"]["output"] + pb["tokens"]["output"],
         parents_usd=pb["usd"]["output"], subagents_usd=sb["usd"]["output"])
    one_h = r["parents"]["one_hour_cache_ttl"]
    item("writes", max(writes_in - miss_spend - st_usd, 0.0), measure="estimated (measured writes less the "
         "separately listed items)", one_hour_premium_usd=one_h["usd_1h_write_premium_paid"],
         one_hour_net_usd=one_h["net_usd"])
    for key in ("returned_after_expiry", "subagent_resumed_after_expiry", "subagent_long_wait", "tools_changed",
                "model_changed", "ttl_switch", "compaction", "earlier_changed", "ttl_unknown", "unexplained"):
        rows = groups.get(key)
        if not rows:
            continue
        spend = sum(x["spend"] or 0 for x in rows)
        extra = sum(x["usd"] or 0 for x in rows)
        common = {"tokens": sum(x["tokens"] for x in rows), "count": len(rows),
                  "measure": "measured (tokens x list price); cause inferred from records",
                  "gap_hours_median": round(statistics.median([x["gap"] for x in rows]) / 3600.0, 2),
                  "unpriced": sum(1 for x in rows if x["spend"] is None),
                  "by_request_source": dict(Counter(x["source"] for x in rows))}

        def fresh(rows_):
            # A fresh start would have written its own first prompt, less what is still cached.
            return sum(max(x["tokens"] - max(x["first_prompt"] - x["read"], 0), 0) * x["wprice"] / 1e6
                       for x in rows_ if x["wprice"] is not None)
        if key == "returned_after_expiry":
            comp = [x for x in rows if x["cls"] == "compaction"]
            item(key, spend, avoidable=fresh(rows),
                 usd_if_cache_had_been_warm=_money(sum(x["usd"] or 0 for x in rows if x["cls"] != "compaction")),
                 warm_note="excludes the returns with a compaction in the gap, which a warm cache would not "
                           "have avoided",
                 of_which_compaction_in_gap={"count": len(comp), "usd": _money(sum(x["spend"] or 0 for x in comp))},
                 tokens_rewritten_median=round(statistics.median([x["tokens"] for x in rows])),
                 context_before_return_median=round(statistics.median([x["prev_prompt"] for x in rows])),
                 read_at_return_median=round(statistics.median([x["read"] for x in rows])), **common)
        elif key == "subagent_resumed_after_expiry":
            item(key, spend, avoidable=extra, usd_avoided_by_fresh_spawn_instead=_money(fresh(rows)), **common)
        elif key == "ttl_switch":
            vers = sorted({x["version"] for x in rows if x["version"] != "other"},
                          key=lambda v: tuple(int(n) for n in v.split(".")))
            item(key, spend, avoidable=extra, **common,
                 followed_a_return_after_expiry_or_compaction=sum(1 for x in rows if x["after_expired_or_compaction"]),
                 claude_code_versions=(vers[0] + " to " + vers[-1]) if vers else "n/a (not recorded)")
        elif ITEM_TEXT[key][1] == "avoidable":
            item(key, spend, avoidable=extra, **common)
        else:
            item(key, spend, **common)
    cons = a["conservative"]
    if r["spawns"]["count"] and st_usd:
        item("startup_rewrite", st_usd, a.get("startup_tokens_written_total_est"), r["spawns"]["count"],
             avoidable=cons["usd"], measure="estimated (start-up tokens from byte share)",
             spawns_in_avoidable_figure=cons["spawns_with_estimate"])
    items.sort(key=lambda d: -d["usd"])
    for i, d in enumerate(items):
        d["rank"] = i + 1
    out["items"] = items
    avoid = sum(d["avoidable_usd"] for d in items if isinstance(d.get("avoidable_usd"), float))
    out["avoidable_total"] = {"usd": _money(avoid), "pct_of_total": _pct(avoid, total),
                              "note": "sum of the avoidable figures above, each under its own assumption"}
    mid = [d for d in items if d["key"] in ("tools_changed", "model_changed", "ttl_switch")]
    out["mid_session_changes"] = {"count": sum(d["count"] for d in mid),
                                  "avoidable_usd": _money(sum(d["avoidable_usd"] for d in mid)),
                                  "items": [d["key"] for d in mid]}
    out["not_seen"] = [ITEM_TEXT[k][0] for k in ("returned_after_expiry", "subagent_resumed_after_expiry",
                                                 "tools_changed", "model_changed", "ttl_switch")
                       if not groups.get(k)]
    return out


# --------------------------------------------------------------------------- report

def build_report(projects_dir, since_ts=None, now=None):
    stats = Counter()
    spawns, sub_runs, parent_runs, record_types = discover(projects_dir, since_ts, stats)
    result = analyse(spawns, stats, record_types)
    used = [s for s in spawns if s.get("msg_tokens")]
    mt, mb = sum(s["msg_tokens"] for s in used), sum(s["msg_bytes"] for s in used)
    bpt = mb / mt if mt and mb else 3.0
    result["spend"] = analyse_spend(sub_runs, parent_runs, bpt, now=now)
    miss_rows = result["spend"].pop("_miss_rows")
    result["spend"]["bytes_per_token_source"] = (
        "measured on subagent first requests (message bytes / message tokens)" if mt and mb
        else "default 3.0 (no subagent first requests to calibrate on)")
    result["parents"] = analyse_parents(parent_runs, miss_rows)
    result["context_fill"] = analyse_context_fill(
        [(run, run["in_range_turns"]) for run in parent_runs.values()] +
        [(run, run["turns"]) for m, run in sub_runs if m["in_range"]], bpt)
    result["summary"] = build_summary(result, miss_rows, parent_runs, sub_runs)
    result["sources"] = dict(stats)
    run_at = datetime.fromtimestamp(now, timezone.utc) if now else datetime.now(timezone.utc)
    result["run_at_utc"] = run_at.strftime("%Y-%m-%d %H:%M")
    result["share_block"] = share_block(result)
    return result


# --------------------------------------------------------------------------- share block

REPO_URL = "https://github.com/lizliu27/claude-code-usage-audit"
SHARE_HEADING = "Summary to share (safe to paste: numbers, UTC dates and the repo link only)"


def _usd_str(v):
    return "${:,.2f}".format(v)


def share_block(r):
    """A short plain-text summary for comparing machines. Only figures already in the report.

    Each line holds at most one '$', so GitHub does not read a pair as inline math. A figure that
    cannot be computed here (no requests, no spawns, no request bodies, unpriced models) is 'n/a'
    with a reason, never a zero."""
    s, sp, sm = r["spawns"], r["spend"], r["summary"]
    b = sp["bill"]
    sb, pb = b["subagents"], b["parents"]
    t = sm["total"]
    items = {d["key"]: d for d in sm["items"]}
    lines = ["Claude Code usage audit (%s)" % REPO_URL,
             "- Run %s UTC. Dollars are API list prices, a proxy: plans do not publish allowances in dollars "
             "or tokens." % r["run_at_utc"]]

    def priced(x):
        return x["tokens_total"] > sum(x["unpriced_tokens"].values())

    all_priced = (priced(sb) or priced(pb)) and t["usd"] > 0
    if not t["requests"]:
        why_all = "no recorded requests"
    elif priced(sb) or priced(pb):
        why_all = "recorded spend rounds to zero"
    else:
        why_all = "models not in the price table"
    if all_priced:
        lines.append("- Recorded usage: %s over %s and %s, %s to %s%s" % (
            _usd_str(t["usd"]), _plural(t["parent_sessions"], "parent session"),
            _plural(t["subagent_spawns"], "subagent spawn"), t["first_date_utc"], t["last_date_utc"],
            " (priced models only)" if t["unpriced_tokens"] else ""))
        sp_ = sm["split"]
        lines.append("- Split: parent sessions %s, subagents %s" % (
            _fmt_pct(sp_["parent_sessions"]["pct"]), _fmt_pct(sp_["subagents"]["pct"])))
        lines.append("- Ordinary work: re-reading context %s, writing new context %s, model output %s" % (
            _fmt_pct(items["reads"]["pct_of_total"]), _fmt_pct(items["writes"]["pct_of_total"]),
            _fmt_pct(items["output"]["pct_of_total"])))
        lt = r["parents"]["longest_tenth_of_sessions"]
        lr = sp["context_growth"]["spawns_over_50_turns"]
        lines.append("- Longest tenth of parent sessions: %s; subagent spawns over 50 turns: %s" % (
            "%s of parent spend" % _fmt_pct(lt["share_of_parent_usd_pct"]) if lt["sessions"] and priced(pb)
            else "n/a (no priced parent sessions)",
            "%s of subagent spend" % _fmt_pct(lr["share_of_subagent_usd_pct"]) if s["count"] and priced(sb)
            else "n/a (no priced spawns)"))
        ex = items.get("returned_after_expiry")
        if ex:
            lines.append("- Returns to a session after its cache expired: %d (median gap %s), %s of usage"
                         % (ex["count"], _fmt_gap(ex["gap_hours_median"]), _fmt_pct(ex["pct_of_total"])))
            lines.append("- Of those, saved on the returning requests alone by starting a fresh session instead "
                         "(if the old context was not needed; later re-reads not counted): at most %s"
                         % _usd_str(ex["avoidable_usd"]))
        else:
            lines.append("- Returns to a session after its cache expired: none found")
    else:
        lines.append("- Recorded usage: n/a (%s)" % why_all)
        lines.append("- Returns to a session after its cache expired: n/a (%s)" % why_all)

    # Subagent resumes (dollars only if some subagent request was priced).
    if not s["count"]:
        why = "no spawns"
    elif not sb["tokens_total"]:
        why = "no recorded subagent responses"
    else:
        why = "subagent models not in the price table"
    if priced(sb):
        v = sp["mid_run_misses"]["subagents"]["options"]["resume_within_5_min"]
        lines.append("- Subagents resumed after their 5-min cache expired: %d, %s avoidable by resuming sooner"
                     % (v["resumes_after_ttl"], _usd_str(v["usd_avoidable"])))
    else:
        lines.append("- Subagents resumed after their 5-min cache expired: n/a (%s)" % why)
    other = [items[k] for k in ("tools_changed", "model_changed", "ttl_switch") if k in items]
    if not all_priced:
        lines.append("- Other avoidable cache misses (tools, model or TTL changed mid-session): n/a (%s)" % why_all)
    elif other:
        lines.append("- Other avoidable cache misses (tools, model or TTL changed mid-session): %d, %s"
                     % (sum(d["count"] for d in other), _usd_str(sum(d["avoidable_usd"] for d in other))))
    else:
        lines.append("- Other avoidable cache misses (tools, model or TTL changed mid-session): none found")

    # Start-up re-write (issue #112089): the conservative estimate, plus the median start-up size.
    has_body = bool(s["evidence"].get("request-body"))
    cons = r["avoidable_startup_writes"]["conservative"]
    label = "- Subagent start-up re-write avoidable with a cache breakpoint (anthropics/claude-code#112089): "
    if not s["count"]:
        lines.append(label + "n/a (no spawns)")
    elif not has_body:
        lines.append(label + "n/a (no request bodies recorded)")
    elif isinstance(cons["usd"], str):
        lines.append(label + ("n/a (no spawn followed an identical finished one within 5 min in the same session)"
                              if cons["spawns"] == 0 else "n/a (no start-up token estimate)"))
    elif cons.get("unpriced_tokens") and cons["unpriced_tokens"] >= cons["tokens"]:
        lines.append(label + "n/a (models not in the price table)")
    else:
        lines.append(label + "%s over %d spawns%s" % (_usd_str(cons["usd"]), cons["spawns_with_estimate"],
                                                      " (priced models only)" if cons.get("unpriced_tokens") else ""))
    lines.append(_share_block_line(r["startup_blocks_vs_previous_sibling"], s["count"], has_body))
    lay = r["first_message_layout"]
    sb_bytes, st_tok = lay["startup_bytes"], lay["startup_tokens_est"]
    if has_body and sb_bytes.get("n"):
        size = "%s bytes" % f"{sb_bytes['median']:,}"
        if st_tok.get("n"):
            size += " (about %s tokens)" % f"{st_tok['median']:,}"
        lines.append("- Median subagent start-up context: " + size)
    else:
        lines.append("- Median subagent start-up context: n/a (%s)" % ("no spawns" if not s["count"]
                                                                      else "no request bodies recorded"))
    cf = r["context_fill"]
    srcs = {x["source"]: x["share_of_input_pct"] for x in cf["sources"]}
    if srcs:
        parts = sorted([("tool results", cf["tool_results_share_of_input_pct"]),
                        ("start-up", srcs.get(FILL_START, 0.0)), ("model output", srcs.get(FILL_OUTPUT, 0.0))],
                       key=lambda kv: -(kv[1] or 0))
        lines.append("- Context sent, by source (estimated, share of tokens): "
                     + ", ".join("%s %s" % (k, _fmt_pct(v)) for k, v in parts))
    else:
        lines.append("- Context sent, by source: n/a (no recorded requests)")
    return "\n".join(lines)


def _share_block_line(c, spawn_count, has_body):
    """One line: loose-pairing block comparison and the two breakpoint estimates (tokens, no '$')."""
    label = "- Start-up blocks vs previous sibling (same session, type and model, within 5 min): "
    if not spawn_count:
        return label + "n/a (no spawns)"
    if not has_body:
        return label + "n/a (no request bodies recorded)"
    t = c["loose"]["all_agent_types"]
    n = t.get("with_request_bodies", 0)
    if not n:
        return label + "n/a (no spawn followed a finished sibling within 5 min)"
    n3 = t.get("three_blocks_both", 0)
    if n3:
        blocks = "rules block same in %d of %d, git status in %d of %d" % (
            t.get("rules_same", 0), n3, t.get("git_status_same", 0), n3)
    else:
        blocks = "all blocks same in %d of %d (roles n/a: no pair with 3 leading blocks)" % (
            t.get("all_leading_blocks_same", 0), n)

    def tok(v):
        if isinstance(v["tokens"], str):
            return "n/a (no qualifying pair)" if not v["pairs"] else "n/a (no start-up token estimate)"
        return "%s tokens" % f"{v['tokens']:,}"
    x = c["loose"]
    return label + "%d pairs, %s; avoidable (estimated) with a breakpoint before the brief %s, at the end of " \
        "the rules block %s" % (n, blocks, tok(x["breakpoint_just_before_brief"]),
                                tok(x["breakpoint_at_end_of_rules_block"]) if n3 else "n/a (no 3-block pairs)")


def fmt_dist(d):
    if not d or d.get("n", 0) == 0:
        return "n=0"
    return "median %s (p25 %s, p75 %s), n=%d" % (f"{d['median']:,}", f"{d['p25']:,}", f"{d['p75']:,}", d["n"])


def fmt_money_dist(d):
    if not d or d.get("n", 0) == 0:
        return "n=0"
    return "median $%.2f (p25 $%.2f, p75 $%.2f), n=%d" % (d["median"], d["p25"], d["p75"], d["n"])


def _fmt_tokens(v):
    return v if isinstance(v, str) else f"{v:,}"


def _fmt_usd(v):
    return v if isinstance(v, str) else "$%.2f" % v


def _plural(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else ("es" if word.endswith("s") else "s"))


def _fmt_pct(v):
    return "n/a" if v is None else "%s%%" % v


ALLOWANCE_NOTE = (
    "Dollars are API list prices, used here as a proxy. Anthropic's documentation does not publish how a "
    "subscription's usage limits convert from tokens or dollars: it lists what affects usage (conversation "
    "length, model, effort, tools, files). The Claude Code costs page (https://code.claude.com/docs/en/costs, "
    "'Why usage climbs in a long session') says each message \"re-reads that history at the cached token rate\" "
    "and that after a break the cache has expired and the full context is processed again. So the ranking and "
    "the relative size of items are a guide; the dollar figures are not a share of your allowance.")


def print_summary(r):
    p = print
    s = r["summary"]
    t = s["total"]
    p("What is eating your Claude Code usage  (claude-code-usage-audit, run at %s UTC; all dates UTC)" % r["run_at_utc"])
    p("=" * 72)
    if not t["requests"]:
        p("No recorded requests found.")
        return
    p("Recorded usage [measured]: %s at API list prices, %s tokens, %s requests," % (
        _fmt_usd(t["usd"]), f"{t['tokens']:,}", f"{t['requests']:,}"))
    p("  %d parent sessions and %d subagent spawns, %s to %s" % (
        t["parent_sessions"], t["subagent_spawns"], t["first_date_utc"], t["last_date_utc"]))
    sp = s["split"]
    p("  parent sessions %s (%s), subagents %s (%s)" % (
        _fmt_usd(sp["parent_sessions"]["usd"]), _fmt_pct(sp["parent_sessions"]["pct"]),
        _fmt_usd(sp["subagents"]["usd"]), _fmt_pct(sp["subagents"]["pct"])))
    if t["unpriced_tokens"]:
        p("  not priced: %s tokens on models not in the price table" % f"{t['unpriced_tokens']:,}")
    p("  not priced: %d requests with no recorded response; side requests that leave no record "
      "(e.g. compaction summaries) are not included" % t["requests_without_response"])
    p("  dollars are a proxy for a subscription allowance (see 'Usage allowance' at the end)")
    p("")
    p("Ranked by size (share of recorded usage). Spend is not waste: only items marked AVOIDABLE name a "
      "change that avoids part of them.")
    for d in s["items"]:
        head = "%2d. %10s %6s  %s" % (d["rank"], _fmt_usd(d["usd"]), _fmt_pct(d["pct_of_total"]), d["item"])
        if d.get("count") and d["key"] != "startup_rewrite":
            head += " (%s, median gap %s)" % (_plural(d["count"], "time"), _fmt_gap(d["gap_hours_median"]))
        elif d["key"] == "startup_rewrite":
            head += " (%d spawns)" % d["count"]
        p(head)
        if d["kind"] == "avoidable":
            p("      AVOIDABLE [spend %s; avoidable part estimated]: %s%s%s, by: %s" % (
                d["measure"].split(" ")[0], "at most " if d["key"] == "returned_after_expiry" else "",
                _fmt_usd(d["avoidable_usd"]),
                " on the returning requests only (later re-reads of the old context not counted)"
                if d["key"] == "returned_after_expiry" else "", d["avoided_by"]))
            p("      assumption: " + d["assumption"])
            if d["key"] == "returned_after_expiry":
                p("      " + d["how_it_arises"])
                p("      per return [measured]: context before the return, median %s tokens; re-written, median "
                  "%s; read from cache on the return, median %s" % (
                      f"{d['context_before_return_median']:,}", f"{d['tokens_rewritten_median']:,}",
                      f"{d['read_at_return_median']:,}"))
                c = d["of_which_compaction_in_gap"]
                p("      of which Claude Code compacted the idle session during the gap: %s, %s spent on the "
                  "returns (the compaction summary requests are not recorded and not counted)"
                  % (_plural(c["count"], "return"), _fmt_usd(c["usd"])))
            if "usd_if_cache_had_been_warm" in d:
                p("      for comparison: had the cache still been warm, the other returns would have cost %s less "
                  "(%s)" % (_fmt_usd(d["usd_if_cache_had_been_warm"]), d["warm_note"]))
            if d["key"] == "ttl_switch":
                p("      " + d["how_it_arises"])
                p("      %d of %d followed a return after the cache expired or after an idle compaction; Claude "
                  "Code versions: %s" % (d["followed_a_return_after_expiry_or_compaction"], d["count"],
                                         d["claude_code_versions"]))
            if "usd_avoided_by_fresh_spawn_instead" in d:
                p("      alternative: a fresh subagent instead of the resume would have saved at most %s"
                  % _fmt_usd(d["usd_avoided_by_fresh_spawn_instead"]))
        else:
            p("      ordinary work [%s]: %s" % (d["measure"], d["how_it_arises"]))
        if "parents_usd" in d:
            p("      parent sessions %s, subagents %s" % (_fmt_usd(d["parents_usd"]), _fmt_usd(d["subagents_usd"])))
        if d["key"] == "writes" and isinstance(d.get("one_hour_premium_usd"), str):
            p("      1-hour cache write premium on parent sessions: " + d["one_hour_premium_usd"])
        elif d["key"] == "writes" and d.get("one_hour_premium_usd") is not None:
            net = d["one_hour_net_usd"]
            p("      includes the 1-hour cache write premium on parent sessions, %s; the 1-hour TTL %s here "
              "(estimated; see A.5)" % (_fmt_usd(d["one_hour_premium_usd"]),
                                        "saved up to %s more than it cost" % _fmt_usd(net) if net >= 0
                                        else "cost %s more than it saved" % _fmt_usd(-net)))
    a = s["avoidable_total"]
    p("Avoidable items together: at most %s (%s of recorded usage), each under its own assumption."
      % (_fmt_usd(a["usd"]), _fmt_pct(a["pct_of_total"])))
    m = s["mid_session_changes"]
    if m["count"]:
        p("  of which tools, model or TTL changed mid-session: %s, %s avoidable"
          % (_plural(m["count"], "cache miss"), _fmt_usd(m["avoidable_usd"])))
    if s["not_seen"]:
        p("Not seen here: " + "; ".join(s["not_seen"]) + ".")
    cf = r["context_fill"]
    if cf["sources"]:
        top = ", ".join("%s %s" % (x["source"].split(" (")[0], _fmt_pct(x["share_of_input_pct"]))
                        for x in cf["sources"][:6])
        p("")
        p("What the re-sent context is made of [estimated, share of prompt tokens, not dollars; section B]: "
          "tool results together %s; largest sources: %s" % (_fmt_pct(cf["tool_results_share_of_input_pct"]), top))


def _fmt_gap(hours):
    if hours is None:
        return "n/a"
    if hours >= 1:
        return "%.1f h" % hours
    if hours * 60 >= 1:
        return "%d min" % round(hours * 60)
    return "%d s" % round(hours * 3600)


def print_text(r):
    print_summary(r)
    print_parents(r)
    print_fill(r["context_fill"])
    print_subagents(r)
    print_startup(r)
    p = print
    sp = r["spend"]
    p("")
    p("Usage allowance")
    p("-" * 72)
    p(ALLOWANCE_NOTE)
    p("Prices: %s" % sp["prices_source"])
    p("  %s" % sp["pricing_note"])
    p("Token-size estimates use %.2f UTF-8 bytes per token (%s)."
      % (sp["bytes_per_token_used"], sp["bytes_per_token_source"]))
    p("Sources: %s" % r["sources"])
    if r["unfamiliar_record_count"]:
        p("Records of unfamiliar types in subagent files (ignored; names not printed): %d"
          % r["unfamiliar_record_count"])
    p("--since rule: %s" % r["since_rule"])
    p("")
    p(SHARE_HEADING)
    p("=" * 72)
    p(r["share_block"])


def _print_bill(x, who):
    p = print
    p("  %-9s $%.2f, %s tokens" % (who, x["usd_total"], f"{x['tokens_total']:,}"))
    p("     by type: " + ", ".join("%s $%.2f (%s tok)" % (t, x["usd"][t], f"{x['tokens'][t]:,}")
                                  for t in TOKEN_TYPES))
    for m, v in sorted(x["by_model"].items()):
        p("     %-18s $%.2f over %d requests" % (m, v["usd_total"], v["requests"]))
    if who == "subagents":
        for ph, v in x["by_phase"].items():
            p("     phase %-14s $%.2f, %s tokens, %d requests" % (ph, v["usd"], f"{v['tokens']:,}", v["requests"]))
    for src, v in x.get("by_request_source", {}).items():
        p("     source %-13s $%.2f, %d requests" % (src, v["usd"], v["requests"]))
    if x["unpriced_tokens"]:
        p("     (unpriced: %s)" % ", ".join("%s %s tokens" % (m, f"{t:,}") for m, t in x["unpriced_tokens"].items()))
    p("     requests with no recorded response (not priced): %d" % x["requests_without_response"])


def _print_misses(x, who):
    p = print
    p("  %-9s %d misses, %s tokens re-written, $%.2f extra over a cache read; %d of them with a gap over the TTL%s"
      % (who, x["count"], f"{x['rewritten_tokens']:,}", x["extra_usd_vs_cache_read"],
         x["misses_with_gap_over_ttl_any_cause"],
         " (unpriced misses: %d)" % x["unpriced_misses"] if x["unpriced_misses"] else ""))
    for cname, v in x["by_cause"].items():
        p("     %-62s %3d, %s tok, $%.2f, also gap>TTL %d, gap s %s (median %.1f h)"
          % (cname, v["count"], f"{v['rewritten_tokens']:,}", v["extra_usd_vs_cache_read"],
             v["also_gap_over_ttl"], fmt_dist(v["gap_seconds"]), v["gap_hours_median"]))


def print_parents(r):
    p = print
    sp, pa = r["spend"], r["parents"]
    p("")
    p("A. Parent sessions")
    p("-" * 72)
    p("1. Bill [%s]" % sp["bill"]["label"])
    _print_bill(sp["bill"]["parents"], "parents")
    p("2. Context growth [%s]" % pa["label"])
    p("  sessions: %d; requests per session %s" % (pa["sessions"], fmt_dist(pa["turns_per_session"])))
    for k, v in pa["cache_read_per_turn_by_turn_index"].items():
        p("  cache read on request %-8s %s" % (k, fmt_dist(v)))
    for k, v in pa["cost_by_turn_count"].items():
        p("  sessions with %-8s requests: %3d sessions, $%.2f (%s of parent $), per session %s"
          % (k, v["sessions"], v["usd"], _fmt_pct(v["share_of_parent_usd_pct"]), fmt_money_dist(v["usd_per_session"])))
    lt = pa["longest_tenth_of_sessions"]
    if lt["sessions"]:
        p("  longest tenth of sessions: %d of %d (%d requests or more), %s of parent $"
          % (lt["sessions"], lt["of_sessions"], lt["min_turns"], _fmt_pct(lt["share_of_parent_usd_pct"])))
    rr = pa["rereading_usd"]
    p("  cache reads on later requests: $%.2f (%s of parent $): first-request prefix $%.2f, accumulated "
      "context $%.2f" % (rr["later_turn_cache_reads_total"], _fmt_pct(rr["share_of_parent_usd_pct"]),
                         rr["of_which_first_request_prefix"], rr["of_which_accumulated_context"]))
    mm = sp["mid_run_misses"]
    p("3. Mid-session cache misses [%s]" % mm["label"])
    p("  rule: %s" % mm["rule"])
    p("  cause order: %s" % mm["cause_order"])
    _print_misses(mm["parents"], "parents")
    g = pa["returns_after_cache_expired_by_gap"]
    p("4. Returns after the cache expired [%s]: %d (the summary's item; any cause)" % (g["label"], g["count"]))
    if g["count"]:
        p("  gap hours %s" % fmt_dist(g["gap_hours"]).replace("median ", "median ", 1))
        p("  context before the return, tokens %s" % fmt_dist(g["context_tokens_before_return"]))
        p("  re-written on the return, tokens   %s" % fmt_dist(g["tokens_rewritten_at_return"]))
        p("  read from cache on the return      %s" % fmt_dist(g["tokens_read_from_cache_at_return"]))
        for k, v in g["by_gap"].items():
            p("  gap %-12s %3d misses, %s tokens re-written, $%.2f spent"
              % (k, v["misses"], f"{v['tokens_rewritten']:,}", v["usd_spent"]))
        c = g["of_which_compaction_in_the_gap"]
        p("  of which compacted in the gap: %d, $%.2f spent, re-written %s; compaction minutes after the "
          "previous request %s" % (c["count"], c["usd_spent"], fmt_dist(c["tokens_rewritten"]),
                                   fmt_dist(c["compaction_minutes_after_previous_request"])))
        p("    " + c["note"])
        p("  the alternatives: continuing re-writes the context once; /clear starts at the start-up "
          "size and loses the context; /compact after a break reads the whole history uncached to summarise "
          "it, so it does not avoid the cost (Claude Code prompt-caching docs)")
    p("  cache TTL on parent requests: %s" % (", ".join("%s %d" % kv for kv in pa["cache_ttl_on_parent_requests"].items())
                                              or "n/a (no requests)"))
    o = pa["one_hour_cache_ttl"]
    p("5. One-hour cache TTL on parent sessions [%s]" % o["label"])
    if isinstance(o["net_usd"], str):
        p("  " + o["net_usd"])
    else:
        p("  1-hour write premium paid $%.2f; %d returns 5-60 min later read the cache, saving $%.2f; net $%.2f"
          % (o["usd_1h_write_premium_paid"], o["returns_after_5_to_60_min_that_read_the_cache"],
             o["usd_saved_on_those_returns"], o["net_usd"]))
        p("  assumption: %s" % o["assumption"])


def print_fill(cf):
    p = print
    p("")
    p("B. What fills the context (all sessions and spawns)")
    p("-" * 72)
    p("[%s]" % cf["label"])
    if not cf["sources"]:
        p("  n/a (no requests)")
        return
    p("  requests covered: %d of %d (main request chain of each session or spawn); prompt tokens covered: %s"
      % (cf["requests_covered"], cf["requests_total"], f"{cf['prompt_tokens_covered']:,}"))
    p("  check: attributed / measured growth = %s (1.00 = every added token attributed; the shortfall is "
      "shown as 'not attributed')" % cf["check_attributed_over_measured_growth"])
    p("  images and documents (not sized; their tokens fall in 'not attributed'): %d"
      % cf["images_and_documents_not_sized"])
    bt = cf["bytes_per_token"]
    p("  bytes per token: global %.2f; calibrated: %s" % (bt["global"], ", ".join(
        "%s %.2f (%d pairs)" % (k.replace("tool results: ", ""), v["bytes_per_token"], v["pairs"])
        for k, v in bt["calibrated_sources"].items()) or "none (too few pairs; global ratio used)"))
    p("    rule: " + bt["rule"])
    oc = cf["output_carried_into_next_prompt"]
    p("  model output carried into the next prompt: %s tokens of growth per output token over %d pairs"
      % (oc["median_growth_per_output_token"], oc["pairs"]))
    p("    " + oc["note"])
    p("  tool results together: %s of prompt tokens" % _fmt_pct(cf["tool_results_share_of_input_pct"]))
    p("  %-74s %8s %8s" % ("source", "input", "growth"))
    for x in cf["sources"]:
        if (x["share_of_input_pct"] or 0) < 0.1 and (x["share_of_growth_pct"] or 0) < 0.1:
            continue
        p("  %-74s %8s %8s" % (x["source"], _fmt_pct(x["share_of_input_pct"]), _fmt_pct(x["share_of_growth_pct"])))
    p("  (sources under 0.1% of both are omitted here; --json lists all)")
    p("  how to read: %s" % cf["how_to_read"])


def print_subagents(r):
    p = print
    sp = r["spend"]
    b = sp["bill"]
    p("")
    p("C. Subagents")
    p("-" * 72)
    if r.get("note"):
        p("NOTE: " + r["note"])
    s = r["spawns"]
    p("Spawns: %d (%s to %s); projects: %s" % (s["count"], s["first_date_utc"], s["last_date_utc"], s["projects"]))
    p("Claude Code versions: %s" % s["claude_code_versions"])
    p("Record types in subagent files: %s" % r["record_types_in_subagent_files"])
    p("1. Bill [%s]" % b["label"])
    _print_bill(b["subagents"], "subagents")
    p("  subagent share of spend recorded in local transcripts: %s of dollars, %s of tokens"
      % (_fmt_pct(b["subagent_share_of_usd_pct"]), _fmt_pct(b["subagent_share_of_tokens_pct"])))
    p("  not covered: %s" % b["not_covered"])
    g = sp["context_growth"]
    p("2. Context growth [%s]" % g["label"])
    p("  turns per spawn %s" % fmt_dist(g["turns_per_spawn"]))
    for k, v in g["cache_read_per_turn_by_turn_index"].items():
        p("  cache read on turn %-6s %s" % (k, fmt_dist(v)))
    for k, v in g["cost_by_turn_count"].items():
        p("  spawns with %-6s turns: %3d spawns, $%.2f (%s of subagent $), per spawn %s"
          % (k, v["spawns"], v["usd"], _fmt_pct(v["share_of_subagent_usd_pct"]), fmt_money_dist(v["usd_per_spawn"])))
    lr = g["spawns_over_50_turns"]
    p("  spawns with more than 50 turns: %d of %d spawns, %s of subagent $"
      % (lr["spawns"], lr["of_spawns"], _fmt_pct(lr["share_of_subagent_usd_pct"])))
    rr = g["rereading_usd"]
    p("  cache reads on later turns: $%.2f (%s of subagent $): first-request prefix $%.2f, "
      "accumulated context $%.2f" % (rr["later_turn_cache_reads_total"], _fmt_pct(rr["share_of_subagent_usd_pct"]),
                                     rr["of_which_first_request_prefix"], rr["of_which_accumulated_context"]))
    mm = sp["mid_run_misses"]
    p("3. Mid-run cache misses [%s] (rule and cause order as in A.3)" % mm["label"])
    _print_misses(mm["subagents"], "subagents")
    o = mm["subagents"]["options"]
    v = o["resume_within_5_min"]
    p("  option resume within 5 min [%s]: %d resumes, %s tokens, %s (%s of subagent $)"
      % (v["label"], v["resumes_after_ttl"], f"{v['tokens_rewritten']:,}", _fmt_usd(v["usd_avoidable"]),
         _fmt_pct(v["share_of_subagent_usd_pct"])))
    p("      assumption: %s" % v["assumption"])
    v = o["one_hour_ttl_for_all_subagent_writes"]
    p("  option 1h TTL on all subagent writes [%s]: saves $%.2f, 1h premium on remaining writes $%.2f, net $%.2f"
      % (v["label"], v["usd_saved_on_misses_with_gap_5m_to_1h"],
         v["usd_extra_1h_premium_on_remaining_writes"], v["net_usd"]))
    v = o["one_hour_ttl_on_finishing_request_only"]
    p("  option 1h TTL on the finishing request only [%s]: %d resumes, saves $%.2f, costs $%.2f, net $%.2f"
      % (v["label"], v["resumes_5m_to_1h"], v["usd_saved"], v["usd_extra"], v["net_usd"]))
    p("      assumption: %s" % v["assumption"])
    h = sp["hand_back"]
    p("4. Hand-back [%s]" % h["label"])
    p("  spawns with a report: %d" % h["spawns_with_report"])
    p("  report tokens   %s" % fmt_dist(h["report_tokens_est"]))
    p("  spawn tokens    %s" % fmt_dist(h["spawn_tokens"]))
    p("  spawn dollars   %s" % fmt_money_dist(h["spawn_usd"]))
    p("  spawn tokens per report token %s" % fmt_dist(h["spawn_tokens_per_report_token"]))
    p("  note: %s" % h["note"])
    d = sp["duplicate_reads"]
    p("5. Duplicate reads [%s]" % d["label"])
    p("  subagent Read calls: %d (%d with offset or limit)"
      % (d["subagent_read_calls"], d["subagent_read_calls_with_offset_or_limit"]))
    for k in ("already_read_by_parent_before_spawn", "already_read_by_an_earlier_sibling"):
        v = d[k]
        p("  %-38s %d reads (%d whole-file, %d partial), ~%s tokens, ~$%.2f; same file, other range "
          "(not counted): %d" % (k, v["reads"], v["whole_file"], v["partial"], f"{v['tokens']:,}", v["usd"],
                                 v["same_file_other_range_not_counted"]))
    p("  cost model: %s" % d["cost_model"])
    e = sp["endings"]
    p("6. Endings [%s]" % e["label"])
    for k, v in e["by_kind"].items():
        p("  %-64s %3d spawns, $%.2f, parent saw: %s" % (k, v["spawns"], v["usd"], v["parent_notification_status"]))
    if e["subagent_files_without_usage_not_listed"]:
        p("  subagent files with no recorded request (not spawns in these counts, not listed): %d"
          % e["subagent_files_without_usage_not_listed"])


def print_startup(r):
    p = print
    s = r["spawns"]
    p("")
    p("D. Subagent start-up context written again on each spawn (issue #112089)")
    p("-" * 72)
    p("Evidence per spawn: %s" % s["evidence"])
    p("Cache write TTL on first request: %s" % s["write_ttl"])
    for k, v in s["cache_points_on_first_request"].items():
        p("Cache breakpoints [%s]: %d" % (k, v))
    p("First requests with a breakpoint before the brief: %d" % s["first_requests_with_breakpoint_before_brief"])
    p("First request [measured]")
    fr = r["first_request"]
    for label, b in (("all", fr["all"]), ("read = 0", fr["read_zero"]), ("read > 0", fr["read_positive"])):
        p("  %-16s read  %s" % (label, fmt_dist(b["cache_read"])))
        p("  %-16s write %s" % ("", fmt_dist(b["cache_write"])))
    for key in ("by_agent_type", "by_model"):
        for name, b in fr[key].items():
            p("  %-16s read  %s" % (name[:16], fmt_dist(b["cache_read"])))
            p("  %-16s write %s" % ("", fmt_dist(b["cache_write"])))
    lay = r["first_message_layout"]
    p("messages[0] layout [measured bytes; token split estimated by byte share]")
    p("  start-up blocks per spawn: %s" % lay["startup_blocks"])
    p("  start-up bytes     %s" % fmt_dist(lay["startup_bytes"]))
    p("  brief bytes        %s" % fmt_dist(lay["brief_bytes"]))
    p("  after-brief bytes  %s" % fmt_dist(lay["after_brief_bytes"]))
    p("  start-up tokens    %s" % fmt_dist(lay["startup_tokens_est"]))
    p("  after-brief tokens %s" % fmt_dist(lay["post_brief_tokens_est"]))
    p("  spawns without an estimate: %d; first requests already reading start-up from cache: %d"
      % (lay["spawns_without_estimate"], lay["first_requests_reading_startup_from_cache"]))
    sc = lay["byte_share_self_check"]
    if sc.get("status") == "ok":
        p("  self-check (least squares, %d spawns): tokens/byte start-up %.3f, brief %.3f, after-brief %.3f, "
          "intercept %d; median start-up by fit %s vs by byte share %s (%+.1f%%)"
          % (sc["spawns"], sc["tokens_per_byte"]["startup"], sc["tokens_per_byte"]["brief"],
             sc["tokens_per_byte"]["after_brief"], sc["intercept_tokens"],
             f"{sc['median_startup_tokens_fit']:,}", f"{sc['median_startup_tokens_byte_share']:,}",
             sc["byte_share_vs_fit_pct"] or 0))
    else:
        p("  self-check: %s" % sc["status"])
    w = r["warm_predecessor"]
    p("Warm predecessor [measured] (%s)" % w["rule"])
    for ev, v in w["by_evidence"].items():
        p("  evidence %s: %s" % (ev, v["evidence_used"]))
        for k in ("same_session_5m", "same_session_1h", "same_project_5m", "same_project_1h",
                  "including_in_flight_5m", "including_in_flight_1h", "parallel_only_5m", "parallel_only_1h"):
            p("    %-24s %d spawns (%.1f%%)" % (k, v[k]["spawns"], v[k]["pct"]))
        p("    parallel_only_5m with cache read 0: %d" % v["parallel_only_5m_with_zero_read"])
    c = r["controlled_pairs"]
    p("Controlled pairs (identical prefix, %d-%d s apart) [measured]: %d (%d same session)"
      % (PAIR_MIN_S, PAIR_MAX_S, c["count"], c["same_session"]))
    p("  second read   %s" % fmt_dist(c["second_cache_read"]))
    p("  second write  %s" % fmt_dist(c["second_cache_write"]))
    p("  second read minus tools+system read %s" % fmt_dist(c["second_read_minus_tools_system_read"]))
    p("  second requests whose read covered the start-up blocks: %d" % c["second_read_covered_startup"])
    ex = c["rough_expected_second_with_breakpoint"]
    p("  rough expected second with a breakpoint: %s" % (
        ex if isinstance(ex, str) else "read %s, write %s (%s)" % (f"{ex['read']:,}", f"{ex['write']:,}", ex["note"])))
    a = r["avoidable_startup_writes"]
    p("Avoidable start-up writes [%s]" % a["label"])
    p("  first-request cache writes, total [measured]: %s" % f"{a['first_request_cache_write_total']:,}")
    p("  start-up blocks written on first requests [estimated]: %s tokens, %s"
      % (f"{a['startup_tokens_written_total_est']:,}", _fmt_usd(a["startup_write_usd_est"])))
    for k in ("conservative", "same_project_5m", "wider_scenario"):
        v = a[k]
        line = "  %-16s %s tokens, %s over %d spawns (%d with estimate)" % (
            k, _fmt_tokens(v["tokens"]), _fmt_usd(v["usd"]), v["spawns"], v["spawns_with_estimate"])
        if v.get("unpriced_tokens"):
            line += " (unpriced: %s tokens)" % f"{v['unpriced_tokens']:,}"
        if "net_usd" in v:
            line += "; 1h writes on all first requests cost %s more, net %s" % (
                _fmt_usd(v["extra_usd_for_1h_writes_on_all_first_requests"]), _fmt_usd(v["net_usd"]))
        p(line)
        p("      %s" % v["assumption"])
    p("  wider scenario, start-up blocks only: %s tokens" % _fmt_tokens(a["wider_scenario_startup_only_tokens"]))
    p("  %s" % a["note"])
    print_block_comparison(r["startup_blocks_vs_previous_sibling"])


def _frac(x, n):
    return "n/a" if not n else "%d of %d (%.0f%%)" % (x, n, 100.0 * x / n)


def _fmt_avoid(v):
    if isinstance(v["tokens"], str):
        why = "no qualifying pair" if not v["pairs"] else "no start-up token estimate"
        return "n/a (%s; %d pairs qualify)" % (why, v["pairs"])
    s = "%s tokens, %s over %d pairs (%d with estimate)" % (
        f"{v['tokens']:,}", _fmt_usd(v["usd"]), v["pairs"], v["pairs_with_estimate"])
    if v.get("unpriced_tokens"):
        s += " (unpriced: %s tokens)" % f"{v['unpriced_tokens']:,}"
    return s


def print_block_comparison(c):
    p = print
    p("Start-up blocks compared one by one with the previous sibling [%s]" % c["label"])
    p("  roles: " + c["roles_rule"])
    p("  leading blocks per spawn: %s" % c["leading_block_counts"])
    if c["status"] != "ok":
        p("  " + c["status"])
        return
    for key in ("strict", "loose"):
        x = c[key]
        p("  pairing %s" % x["definition"])
        if not x["pairs"]:
            p("    n/a (no pairs)")
            continue
        p("    %-16s %5s %9s %14s %12s %12s %12s %12s %12s" % (
            "agent type", "pairs", "no bodies", "tools/sys diff", "3 blocks", "rules same", "git st. same",
            "attrib. same", "all same"))
        p("    (x/n: x pairs out of n; 'same' = identical to the predecessor's block; role columns count only "
          "pairs where both have 3 leading blocks)")
        for name, v in list(x["by_agent_type"].items()) + [("all", x["all_agent_types"])]:
            n, n3 = v.get("with_request_bodies", 0), v.get("three_blocks_both", 0)
            p("    %-16s %5d %9d %14s %12s %12s %12s %12s %12s" % (
                name[:16], v["pairs"], v.get("without_request_bodies", 0),
                "%d/%d" % (v.get("tools_system_differ", 0), n), "%d/%d" % (n3, n),
                "%d/%d" % (v.get("rules_same", 0), n3), "%d/%d" % (v.get("git_status_same", 0), n3),
                "%d/%d" % (v.get("attribution_same", 0), n3), "%d/%d" % (v.get("all_leading_blocks_same", 0), n)))
        t = x["all_agent_types"]
        n, n3 = t.get("with_request_bodies", 0), t.get("three_blocks_both", 0)
        p("    [measured] git status block differed in %s of the 3-block pairs; rules block differed in %s; "
          "tools+system differed in %s of pairs with request bodies; request params differed in %s; "
          "block counts differed in %s"
          % (_frac(n3 - t.get("git_status_same", 0), n3), _frac(n3 - t.get("rules_same", 0), n3),
             _frac(t.get("tools_system_differ", 0), n), _frac(t.get("params_differ", 0), n),
             _frac(t.get("block_count_differs", 0), n)))
        for k, label in (("breakpoint_just_before_brief", "(a) just before the brief"),
                         ("breakpoint_just_before_brief_three_block_pairs_only",
                          "(a) on 3-block pairs only"),
                         ("breakpoint_at_end_of_rules_block", "(b) at the end of the rules block")):
            v = x[k]
            p("    %-34s [estimated] %s" % (label, _fmt_avoid(v)))
            p("        assumption: %s" % v["assumption"])


def main(argv=None):
    ap = argparse.ArgumentParser(prog="usage_audit.py", description=__doc__.split("\n")[0])
    ap.add_argument("--projects-dir", default=os.path.expanduser("~/.claude/projects"))
    ap.add_argument("--since", help="report only spawns and parent sessions whose first request is on or "
                                    "after this UTC date (YYYY-MM-DD); earlier spawns still count as "
                                    "predecessors and first readers")
    out = ap.add_mutually_exclusive_group()
    out.add_argument("--json", action="store_true", help="print JSON instead of text")
    out.add_argument("--share", action="store_true",
                     help="print only a short summary that is safe to paste (counts, dollars, UTC dates)")
    args = ap.parse_args(argv)
    since_ts = None
    if args.since:
        try:
            since_ts = datetime.strptime(args.since, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            ap.error("--since must be YYYY-MM-DD")
    if not os.path.isdir(args.projects_dir):
        ap.error("projects dir not found")
    result = build_report(args.projects_dir, since_ts)
    if args.json:
        json.dump(result, sys.stdout, indent=2, sort_keys=True)
        print()
    elif args.share:
        print(result["share_block"])
    else:
        print_text(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
