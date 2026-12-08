# Local results: one Mac

Run: `python3 usage_audit.py` at **2026-12-08 14:59 UTC** (the tool prints its run time). Every figure below comes from that one run's text output. Figures marked "(issue)" are quoted from issue [#112089](https://github.com/anthropics/claude-code/issues/112089). Python 3.9.6. All dates are UTC.

Transcripts keep growing while sessions run, so a later run gives slightly different numbers. At this run one subagent was still running; the tool lists it under endings as "probably still running" ($5.80).

**Dollars** are API list prices per model from https://platform.claude.com/docs/en/about-claude/pricing (retrieved 2026-12-07), each token type priced separately. They are a proxy for how fast a subscription allowance goes, not a share of it: see [Usage allowance](#usage-allowance).

**Not priced:** 240 requests with no recorded response (233 in parent sessions, 7 in subagents; aborted or failed, possibly billed), and side requests that leave no record in the transcripts, such as compaction summary calls.

## The summary

115 parent sessions and 151 subagent spawns, 2026-10-17 to 2026-12-08: **$955.18** recorded, 1,592,419,243 tokens, 10,300 requests. Parent sessions $560.60 (58.7%), subagents $394.58 (41.3%).

Ranked by size. The first three items are ordinary work.

| # | Item | Dollars | Share | Kind | Avoidable part (estimated) and what avoids it |
|---|---|---|---|---|---|
| 1 | Re-reading the conversation on every request (cache reads) | $298.52 | 31.3% | ordinary work, measured | — |
| 2 | Writing new content to the cache (and uncached input) | $266.35 | 27.9% | ordinary work, estimated (measured writes less items 4–11) | — |
| 3 | Model output: replies, tool calls, thinking | $260.89 | 27.3% | ordinary work, measured | — |
| 4 | Returning to a session after its cache expired (93 times, median gap 10.9 h) | $96.96 | 10.2% | avoidable; spend measured | at most $79.47, by starting a fresh session (`/clear`) when the old context is not needed |
| 5 | Resuming a finished subagent after its 5-min cache expired (18 times, median gap 10 min) | $16.38 | 1.7% | avoidable; spend measured | $15.76, by resuming within 5 minutes |
| 6 | Tool list or system prompt changed mid-session (14 times) | $5.19 | 0.5% | avoidable; spend measured | $5.07, by keeping tools and system prompt fixed within a session |
| 7 | Cache TTL changed between two requests seconds apart (5 times) | $4.73 | 0.5% | avoidable; spend measured | $4.64, by a harness change: one TTL for consecutive requests |
| 8 | Subagent start-up context written again on each spawn (issue #112089) | $3.31 | 0.3% | avoidable; spend estimated | $0.37, by a harness change: a cache breakpoint after the start-up blocks |
| 9 | Model switched mid-session (1 time) | $1.07 | 0.1% | avoidable; spend measured | $1.04, by switching at the start of a session or after a break |
| 10 | Cache rebuilt after compaction (4 times) | $1.05 | 0.1% | ordinary work, measured | — |
| 11 | Cache miss with no identified cause (1 time) | $0.74 | 0.1% | ordinary work (not counted as avoidable) | — |

The avoidable figures together are at most **$106.35 (11.1%)**, each under its own assumption. Items 4–11 count the tokens re-written after a cache miss, at the write price; items 1–11 add up to the total.

What this says, for this machine only:

- **Most usage is the cost of doing the work.** Re-reading a growing conversation (31.3%), writing what is new (27.9%) and the model's output (27.3%) are the three largest items. In parent sessions the longest tenth of sessions (12 of 115, 106 requests or more) account for 54.6% of parent dollars; in subagents, spawns with more than 50 turns (33 of 151) account for 48.5% of subagent dollars.
- **The largest avoidable item is returning to an old session.** 93 times a session was continued after its 1-hour cache had expired, most often after hours or days (median 10.9 h). Each time the whole context, median 135,281 tokens, was written again.
- **Subagents are a smaller story than they first looked.** They are 41.3% of usage. The largest avoidable subagent item, resuming them late, is $15.76 (4.0% of subagent dollars); the start-up re-write is $0.37.

## Usage allowance

What Anthropic's documentation says, read on 2026-12-08:

- Claude Code's cost page says the dollar figure in `/usage` is computed locally from tokens at list price and that for Pro, Max and Ultra subscribers "the session cost figure isn't relevant for billing purposes". Subscribers see plan usage bars and a breakdown instead. ([Manage costs effectively](https://code.claude.com/docs/en/costs))
- The Help Center lists what affects usage: message length, attachment size, current conversation length, tool use, model choice, effort level and multi-step tasks. It says "Content in projects is cached and counts less against your limits when reused", "Caches expire after a period of inactivity", and "If you come back to a project after a long break, your first message counts that content in full again." ([Usage limit best practices](https://support.claude.com/en/articles/9797557-usage-limit-best-practices))
- Limits are a five-hour session limit and weekly limits, shared across Claude and Claude Code. ([How do usage and length limits work?](https://support.claude.com/en/articles/11647753-understanding-usage-and-length-limits); [Use Claude Code with your Pro, Max, or Ultra plan](https://support.claude.com/en/articles/11145838-using-claude-code-with-your-max-plan))
- None of these pages gives a conversion from tokens or dollars to a share of the allowance, or a weight per token type.

So this tool uses list-price dollars as a **proxy**. It can tell a subscription user which items are large relative to each other, under the assumption that the plan weighs token types roughly as the price list does (the docs support the direction: cached content counts less). It cannot tell what share of the five-hour or weekly limit any item used.

## A. Parent sessions

### Bill (measured)

$560.60, 917,574,523 tokens.

| Token type | Dollars | Tokens |
|---|---|---|
| Uncached input | $0.16 | 22,110 |
| 5-minute cache write | $13.22 | 2,190,003 |
| 1-hour cache write | $239.45 | 24,245,595 |
| Cache read | $173.09 | 885,798,929 |
| Output | $134.68 | 5,317,886 |

- By model: claude-opus-5-5 $309.72 (3,386 requests), claude-fable-5-2 $146.96 (758), claude-fable-5-1 $78.50 (401), claude-sonnet-5-5 $25.42 (719).
- By request source: main thread $542.33 (5,142 requests), Agent SDK $18.17 (121), no request record $0.09 (1).

### Context growth (spend, not waste)

Requests per session: median 20 (p25 8, p75 50).

| Request | Median cache read (tokens) |
|---|---|
| 1 | 26,927 |
| 2–10 | 63,795 |
| 11–50 | 121,532 |
| 51–100 | 199,372 |
| 101–250 | 205,869 |
| 251–500 | 356,462 |
| 501+ | 213,210 |

| Requests per session | Sessions | Dollars | Share of parent $ | Median per session |
|---|---|---|---|---|
| 1–10 | 34 | $14.54 | 2.6% | $0.24 |
| 11–50 | 52 | $113.24 | 20.2% | $1.27 |
| 51–100 | 17 | $126.71 | 22.6% | $4.89 |
| 101–250 | 10 | $157.39 | 28.1% | $13.93 |
| 251–500 | 1 | $57.92 | 10.3% | $57.92 |
| 501+ | 1 | $90.79 | 16.2% | $90.79 |

Cache reads on requests after the first cost $172.61 (30.8% of parent dollars): $123.70 re-reads context the session built up, $48.91 re-reads the first request's prefix (split estimated).

### Mid-session cache misses (counts and tokens measured; causes inferred from records)

115 misses, 11,268,847 tokens re-written, $106.79 more than cache reads would have cost. 93 of them had a gap longer than the TTL.

| Cause (first match in the fixed order) | Misses | Extra $ over a read | Median gap | Of these, gap > TTL |
|---|---|---|---|---|
| Gap > TTL | 65 | $76.16 | 10.9 h | 65 |
| Compaction | 19 | $8.40 | 5.2 h | 18 |
| Tools/system changed | 19 | $8.75 | 176 s | 5 |
| Model changed | 6 | $8.13 | 18.5 h | 5 |
| Cache TTL changed between requests | 5 | $4.64 | 6 s | 0 |
| Unexplained | 1 | $0.72 | 1,223 s | 0 |

The summary groups these differently: any miss with a gap longer than the TTL counts as "returning after the cache expired" (93), because the cache had expired whatever else changed; the other causes in the summary count only misses within the TTL.

### Returning after the cache expired: the fair comparison

| Gap | Misses | Tokens re-written | Dollars spent |
|---|---|---|---|
| 1–2 h | 18 | 1,369,634 | $14.65 |
| 2–8 h | 24 | 2,779,630 | $26.33 |
| 8–24 h | 24 | 2,491,272 | $23.85 |
| 24–72 h | 13 | 1,425,179 | $17.45 |
| 72 h or more | 14 | 1,845,769 | $14.68 |

Gap median 10.9 h (p25 2.5 h, p75 36.8 h). Context at return: median 135,281 tokens (p25 89,780, p75 237,706).

The re-writes cost $96.96. Against what? A user coming back after hours has three choices:

1. **Continue** (what happened): the whole context is written to the cache again.
2. **Compact first**: per the [prompt-caching docs](https://code.claude.com/docs/en/prompt-caching) ("Compacting the conversation"), after a break the summary request reads the history uncached, so this does not avoid the cost; it only makes later requests smaller.
3. **Start fresh** (`/clear` or a new session): the first request writes only the start-up context, and the old context is lost.

"Had the cache still been warm" would have saved $94.96, but no habit keeps a cache warm through a night. The tool therefore reports the avoidable part against choice 3: **at most $79.47**, assuming a fresh session starts at the size this session's first request had, and the old context was not needed afterwards (if it was, rebuilding it costs more and the saving shrinks). It covers the returning request only. The records cannot say whether the old context was needed, so this is an upper bound.

### Cache TTL changed between two requests (new cause in this version)

In these cases one main-thread request wrote the context with a 5-minute TTL and the next, 6 seconds later (median), asked for a 1-hour TTL, did not read that entry, and wrote the same context again. That is 435,639 tokens written twice, $4.64 more than a cache read. A harness change (one TTL for consecutive requests of a conversation) would avoid it, assuming the second request would then have read the first one's entry. The previous version counted these as "unexplained". Before (previous version, run at 2026-12-08 14:43 UTC): unexplained 6 misses, $5.36; now TTL changed 5, $4.64, and unexplained 1, $0.72. Nothing else changed.

### The 1-hour cache TTL (estimated)

On a subscription, Claude Code gives the main conversation a 1-hour TTL by default ([docs](https://code.claude.com/docs/en/prompt-caching), "Which TTL each request gets"). Here its write premium cost $89.79. 257 requests came 5–60 minutes after the previous one and read the cache; with a 5-minute TTL they would have written it, about $361.11 more (an upper bound). Net: the 1-hour TTL saved up to $271.31.

## B. What fills the context (estimated)

For each session and spawn, every request's prompt is split into the start-up context and what was added since. Growth between two requests is measured; it is attributed to the previous request's output (measured tokens) and to the content recorded in between (tool results by tool, attachments, prompts; bytes ÷ 2.64 bytes per token). 10,281 of 10,300 requests covered, 1,579,241,845 prompt tokens.

Check: attributed ÷ measured growth = 0.88. The shortfall goes to "not attributed". A likely part of it: tool results seem to have more tokens per byte than the 2.64 bytes per token calibrated on subagent first requests. 62 images and documents were not sized.

| Source | Share of all input sent | Share of growth |
|---|---|---|
| Start-up context (system prompt, tools, CLAUDE.md, first message) | 24.8% | 0.0% |
| Tool results: Bash | 24.3% | 31.4% |
| Model output (replies, tool calls, thinking) | 22.8% | 33.1% |
| Not attributed | 7.9% | 12.4% |
| Context carried over after compaction or a rewrite | 6.6% | 0.0% |
| Tool results: Read | 5.8% | 13.2% |
| Attachments | 2.8% | 3.4% |
| Harness messages (skill and command bodies, reminders) | 2.3% | 2.3% |
| Tool results: mcp-tool-1 | 0.6% | 0.2% |
| Tool results: WebSearch | 0.5% | 1.7% |
| Tool results: other-tool-1 | 0.5% | 0.4% |
| Tool results: WebFetch | 0.3% | 1.1% |
| Your prompts | 0.3% | 0.3% |

"Share of all input sent" weighs content by how many later requests carry it. MCP and custom tool names are replaced by placeholders.

## C. Subagents

### Bill (measured)

$394.58, 674,844,720 tokens: uncached input $0.04, 5-minute cache write $142.90, cache read $125.43, output $126.21. First requests $26.21 (151 requests); later turns $368.37 (4,885 requests).

### Context growth (spend, not waste)

| Turns per spawn | Spawns | Dollars | Share of subagent $ | Median per spawn |
|---|---|---|---|---|
| 1–5 | 9 | $2.44 | 0.6% | $0.01 |
| 6–10 | 25 | $22.96 | 5.8% | $0.74 |
| 11–25 | 40 | $74.57 | 18.9% | $1.44 |
| 26–50 | 44 | $103.27 | 26.2% | $2.04 |
| 51–100 | 29 | $146.57 | 37.1% | $4.63 |
| 101+ | 4 | $44.76 | 11.3% | $10.33 |

Cache reads on later turns: $125.20 (31.7% of subagent dollars): $88.24 own context, $36.96 first-request prefix (split estimated).

### Mid-run cache misses

21 misses, 3,260,756 tokens re-written, $16.40 more than cache reads. 18 were a finished subagent resumed after its 5-minute cache expired (median gap 607 s, $15.76); 3 were compaction ($0.65).

- Resuming within 5 minutes would avoid $15.76. A fresh subagent instead of the resume would save at most $13.74 and lose the context.
- 1-hour TTL on all subagent writes (estimated): saves $15.09, premium $76.32, net −$61.23.
- 1-hour TTL on the finishing request only (estimated): net −$241.67, because per the [prompt-caching docs](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) ("Mixing different TTLs") the whole prompt would be billed as a 1-hour write.

### Hand-back, duplicate reads, endings

- 149 spawns handed back a report: median 2,522 report tokens (estimated) for a median spawn of 2,581,790 tokens ($1.82); median 1,030 spawn tokens per report token. Spend, not waste.
- Duplicate `Read` calls: 16 reads already made by the parent before the spawn (~$1.02), 80 already made by an earlier sibling (~$8.83). Not counted as avoidable: passing the content down in the brief also costs tokens.
- Endings: hand-back 149 ($387.93), final text without the hand-back tool 1 ($0.84), API error 1 ($0.00), probably still running 1 ($5.80).

## D. Start-up context written again on each spawn, compared with issue #112089

| Measure | Issue | This machine |
|---|---|---|
| First requests | 3,133 (issue) | 151 |
| First-request cache read, median | 25,318 (issue) | 0 (p75 18,702) |
| First-request cache write, median | 66,826 (issue) | 31,961 overall; 39,574 with read = 0 (88 spawns); 20,961 with read > 0 (63 spawns) |
| Start-up blocks | ~117 KB (issue) | median 12,932 bytes; median 5,155 tokens (estimated) |
| Controlled pairs | 684 (issue) | 12, all in the same session |
| Second request of a pair: read / write | ~25–29K / ~66–68K (issue) | median 19,509 / 21,850; 0 of 12 read the start-up blocks |
| Warm predecessor within 5 min | 18.8% (issue) | 7.9% (12) with the predecessor's reply back; 38.4% (58) including in-flight siblings |
| Warm predecessor within 1 h | 37.5% (issue) | 15.2% (23); 45.0% (68) including in-flight siblings |

The start-up blocks written on all first requests come to 623,322 tokens, $3.31 (estimated). A cache breakpoint after them would save $0.37 in the conservative case (12 spawns), and $2.14 in a wider scenario that also needs a 1-hour TTL, whose premium makes it a net −$12.93.

**The tool confirms the issue's mechanism:** no first request had a cache breakpoint before the brief, and 0 of 12 controlled pairs read the start-up blocks from cache. The size differs: start-up blocks here are a median 12,932 bytes against about 117 KB on the issue author's machine, and most siblings here ran in parallel, where a breakpoint would not help. On a machine with a large start-up context and sequential spawns, the issue's figures are the better guide.

Self-check of the start-up estimate: a least-squares fit gives 0.418 tokens per byte for start-up text against 0.386 for the brief, so splitting by byte share undercounts start-up tokens by 9.4%.

## Limits

- One machine, one heavy user, about seven weeks; 141 of 151 subagent spawns in one project. Read the percentages as rough; they do not generalise.
- Dollars are API list prices and a proxy for allowance (see above).
- Estimates: the avoidable figures, the start-up token split, the context-fill shares, report and duplicate-read tokens (from bytes, 2.64 bytes per token measured on subagent first requests), and the split of the write item.
- Not priced: requests with no recorded response; side requests that leave no record (compaction summaries and other helper requests).
- Miss causes are inferred from records (compaction markers, request `base`/`keep`, tools/system shape, model, TTL, how the previous reply ended) and assigned in a fixed order.
