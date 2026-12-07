# Local results: one Mac

Run: `python3 subagent_tax.py` at 2026-12-07 13:51 UTC. The tool prints its run time. Every figure below comes from that run's text output, except figures marked "(issue)", which are quoted from issue #112089. Python 3.9.6. All dates are UTC.

The transcripts keep growing while sessions run, so a later run gives slightly different numbers. At this run one spawn was still running; the tool lists it under endings as "probably still running" ($10.05).

Prices are API list prices per model from https://platform.claude.com/docs/en/about-claude/pricing (retrieved 2026-12-07), with each token type priced separately. They are not what a subscription plan pays.

Scope: this is spend recorded in local transcripts. The tool does not price these:
- requests with no recorded response: 229 in parent sessions and 7 in subagents. They were aborted or failed, and may still have been billed.
- compaction summary calls and other side requests that leave no record in the transcripts.

## The largest items

1. **Most subagent spend is ordinary work, and it grows with run length.**
   - Subagents cost **$331.63**, which is 38.1% of the spend recorded in local transcripts. Parent sessions cost $538.42; $18.04 of that (118 requests) came from Agent SDK sessions.
   - The subagent bill by token type:
     - 5-minute cache writes: $118.25
     - cache reads: $113.76
     - output: $99.58
     - uncached input: $0.04
   - Cache reads on turns after the first cost $113.55 (34.2% of subagent dollars):
     - $80.01 re-reads context the spawn built up itself.
     - $33.54 re-reads the first request's prefix.
   - Spawns with more than 50 turns are 31 of 135 spawns but account for 53.9% of subagent dollars.
   - **This is spend, not waste.**

2. **The largest avoidable item is resuming a finished subagent after its cache expired.**
   - 18 times, a subagent that had finished was resumed later. "Finished" means it had called the hand-back tool or ended its reply. The median gap was 607 s.
   - By then the 5-minute cache had expired, so the context was written again: 3,126,162 tokens. That cost **$15.76** more than cache reads would have, or 4.8% of subagent dollars.
   - **What avoids it:** a user or coordinator habit of resuming within 5 minutes. Starting a fresh subagent instead avoids only part of the cost: the new spawn pays its own first-request write (median 31,872 tokens) and loses the context.
   - **Harness options (estimated) both lose money:**
     - **1-hour TTL on all subagent writes:** saves $15.09, adds $61.53 in 1-hour write premium, net −$46.44.
     - **1-hour TTL on the finishing request only:** net −$190.53. The prompt-caching docs ("Mixing different TTLs") say a hit on a 5-minute entry does not count when a 1-hour breakpoint after it misses. So the finishing request's whole prompt would be billed as a 1-hour write.

3. **The v1 item (start-up context re-written on each spawn) is small here.**
   - The start-up blocks are a median 4,896 tokens per spawn (estimated).
   - A cache breakpoint before the brief would save **51,534 tokens, $0.25** (conservative, estimated).

**Parent sessions, for context.** They had 109 mid-run misses, costing $99.03 more than cache reads would have. The largest cause is gaps longer than the 1-hour TTL: 61 misses, $69.42, median gap 10.5 h. Parent sessions are outside this tool's scope.

## Section by section

### 1. Bill (spend recorded in local transcripts, measured)

| | Subagents | Parents |
|---|---|---|
| Dollars | $331.63 | $538.42 |
| Tokens | 612,816,579 | 897,613,875 |
| Uncached input | $0.04 | $0.16 |
| 5-minute cache write | $118.25 | $13.22 |
| 1-hour cache write | $0.00 | $226.40 |
| Cache read | $113.76 | $169.48 |
| Output | $99.58 | $129.16 |
| Requests with no recorded response (not priced) | 7 | 229 |

- **Subagents, by model:**
  - claude-opus-5-5: $311.06 (4,229 requests)
  - claude-fable-5-2: $12.39
  - claude-sonnet-5-5: $8.15
  - claude-haiku-5-5: $0.03
- **Subagents, by phase:** first requests $21.54 (135 requests); later turns $310.09 (4,462 requests).
- **Parents, by request source:**
  - main thread: $520.27 (4,968 requests)
  - Agent SDK: $18.04 (118 requests)
  - no request record: $0.09 (1 request)

### 2. Context growth (spend, not waste)

Turns per spawn: median 26 (p25 10, p75 46).

Median cache read per turn:

| Turn | Median cache read (tokens) |
|---|---|
| 1 | 0 |
| 2–5 | 48,106 |
| 6–10 | 72,750 |
| 11–25 | 101,495 |
| 26–50 | 144,696 |
| 51–100 | 211,630 |
| 101+ | 221,050 |

Cost by run length:

| Turns per spawn | Spawns | Dollars | Share of subagent $ | Median per spawn |
|---|---|---|---|---|
| 1–5 | 9 | $2.44 | 0.7% | $0.01 |
| 6–10 | 25 | $22.96 | 6.9% | $0.74 |
| 11–25 | 31 | $46.41 | 14.0% | $1.33 |
| 26–50 | 39 | $81.11 | 24.5% | $1.96 |
| 51–100 | 27 | $133.95 | 40.4% | $4.56 |
| 101+ | 4 | $44.76 | 13.5% | $10.33 |

### 3. Mid-run cache misses (counts and tokens measured; causes inferred from records)

**Subagents:** 21 misses, 3,260,756 tokens re-written, $16.40 more than cache reads would have cost. 18 of the 21 had a gap longer than the TTL.

| Cause | Misses | Tokens re-written | Extra $ | Median gap |
|---|---|---|---|---|
| Resumed after finishing (hand-back or final reply), gap > TTL | 18 | 3,126,162 | $15.76 | 607 s |
| Compaction | 3 | 134,594 | $0.65 | 155 s |

**Parents:** 109 misses, $99.03 extra. 87 of them had a gap longer than the TTL.

| Cause | Misses | Extra $ | Median gap | Of these, gap > TTL |
|---|---|---|---|---|
| Gap > TTL | 61 | $69.42 | 37,814 s (10.5 h) | 61 |
| Tools/system changed | 19 | $8.75 | 176 s | 5 |
| Compaction | 17 | $7.39 | 15,219 s (4.2 h) | 16 |
| Model changed | 6 | $8.13 | 66,676 s (18.5 h) | 5 |
| Unexplained | 6 | $5.36 | 7 s | 0 |

Each miss gets the first matching cause in this fixed order: compaction, model changed, tools/system changed, resumed after finishing, earlier messages changed, gap > TTL, unexplained. Because causes overlap, the "gap > TTL" count is a lower bound. The last column shows how many misses with another cause also had a gap longer than the TTL.

### 4. Hand-back size (spend, not waste)

- 134 spawns handed back a report at least once. That includes the spawn still running at run time, which is why the endings table shows 133.
- Report size: median 2,496 tokens (estimated from bytes).
- Spawn size: median 2,543,608 tokens, $1.65.
- Spawn tokens per report token: median 1,046 (p25 482, p75 2,018).
- I make no claim about whether the parent used the report. One possible signal would be the parent re-reading the same files after the report arrives. It is weak:
  - a re-read can mean checking the report rather than ignoring it;
  - shell reads are not tied to file paths;
  - a parent can use a report without leaving any trace.

  So it was not built.

### 5. Duplicate reads (spend, estimated; not shown to be avoidable)

There were 409 subagent `Read` calls; 221 of them used offset or limit. Reads are compared by a hash of the path and by line range, in order of read time.

| Already read by | Reads | Whole-file / partial | Tokens | Cost | Same file, other range (not counted) |
|---|---|---|---|---|---|
| Parent, before the spawn | 13 | 5 / 8 | ~98,594 | ~$0.86 | 0 |
| An earlier sibling (earlier read time) | 70 | 47 / 23 | ~1,088,675 | ~$7.68 | 2 |

- **Cost model:** the file's tokens are written to cache once at the 5-minute price, then read on every later turn of that spawn.
- **Not counted as avoidable:** passing the content down in the brief also costs tokens.
- **Not covered:** shell reads (`cat`, `grep`).

### 6. Endings (spend, measured)

| Ending | Spawns | Cost |
|---|---|---|
| Hand-back | 133 | $320.74 |
| Final text reply, no hand-back tool | 1 | $0.84 |
| API error | 1 | $0.00 |
| Probably still running | 1 | $10.05 |

No spawn stopped mid-task.

### 7. Start-up section (v1), compared with issue #112089

| Measure | Issue | This machine |
|---|---|---|
| First requests | 3,133 (issue) | 135 (2026-10-17 to 2026-12-07) |
| First-request cache read, median | 25,318 (issue) | 0 (p75 17,696) |
| First-request cache write, median | 66,826 (issue) | 31,872 overall; 39,461 with read = 0 (79 spawns); 20,776 with read > 0 (56 spawns) |
| Start-up blocks | ~117 KB (issue) | median 12,690 bytes; median 4,896 tokens (estimated) |
| Controlled pairs | 684 (issue) | 10, all in the same session |
| Second request of a pair: read / write | ~25–29K / ~66–68K (issue) | median 18,602 / 21,443; 0 of 10 read the start-up blocks |
| Second request with a breakpoint (rough: combination of two medians) | ≈75K / ≈17K (issue) | 23,596 / 16,449 |
| Warm predecessor within 5 min | 18.8% (issue) | 7.4% (10) counting only predecessors whose reply was back; 37.0% (50) including in-flight siblings |
| Warm predecessor within 1 h | 37.5% (issue) | 14.1% (19); 43.0% (58) including in-flight siblings |
| Sibling within 5 min still in flight | — | 40 spawns, of which 28 had cache read 0 |

**What the first-request write contains.** When tools+system were not read from cache (79 spawns), the median write is 39,461 tokens. That covers tools+system, the start-up blocks (median 4,896 tokens, estimated) and the content after the brief (median 14,750 tokens, estimated).

**Avoidable start-up writes (estimated; needs a cache breakpoint before the brief):**

| Scenario | Spawns | Tokens | Dollars |
|---|---|---|---|
| Conservative | 10 | 51,534 | $0.25 |
| Same project, within 5 min | 10 | 51,534 | $0.25 |
| Wider: 1-hour TTL, and the brief moved after the shared blocks | 19 (17 with an estimate) | 297,380 | $1.43 saved; the 1-hour writes on all first requests cost $12.37 more, so net −$10.94 |

In the wider scenario, the start-up blocks alone account for 88,125 tokens.

**Self-check of the estimate.** A least-squares fit gives 0.412 tokens per byte for start-up text, against 0.386 for the brief and 0.374 for content after the brief. So splitting tokens by byte share undercounts start-up tokens by 8.4%: median 4,896 against 5,346 from the fit.

**Verdict: partly reproduces the issue.**
- **The mechanism matches.** There is no cache breakpoint before the brief, and 0 of 10 controlled pairs read the start-up blocks from cache.
- **The size does not.** This machine's start-up blocks are a median 12,690 bytes, against the issue's ~117 KB.
- **Most siblings ran in parallel.** Most siblings here were launched in parallel, and a breakpoint would not help those anyway.

## Sample size and limits

- 135 spawns, 125 of them in one project. Read the percentages as rough.
- Dollar figures are list-price estimates.
- Report and duplicate-read token counts are estimated from bytes, at 2.64 bytes per token measured on this machine.
- Miss causes are inferred from records (compaction markers, request `base`/`keep`, tools/system shape, model, how the previous reply ended) and assigned in a fixed order.
- Not checked: the issue's `CLAUDE_CODE_NORMALIZE_PREFIX_CACHE` experiment, and subagents that older Claude Code versions stored inside the main session file.
