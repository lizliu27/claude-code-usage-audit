# Local results: one Mac

Run: `python3 usage_audit.py` at **2026-12-08 15:19 UTC** (the tool prints its run time). Every figure below comes from that one run's output. Figures marked "(issue)" are quoted from issue [#112089](https://github.com/anthropics/claude-code/issues/112089). Python 3.9.6. All dates are UTC.

Transcripts keep growing while sessions run, so a later run gives slightly different numbers. At this run one subagent was still running; the tool lists it under endings as "probably still running" ($11.16).

**Dollars** are API list prices per model from https://platform.claude.com/docs/en/about-claude/pricing (retrieved 2026-12-07), each token type priced separately. They are a proxy for how fast a subscription allowance goes, not a share of it: see [Usage allowance](#usage-allowance).

**Not priced:** 240 requests with no recorded response (233 in parent sessions, 7 in subagents; aborted or failed, possibly billed), and side requests that leave no record in the transcripts, such as compaction summary calls.

## The summary

115 parent sessions and 152 subagent spawns, 2026-10-17 to 2026-12-08: **$963.87** recorded, 1,606,082,251 tokens, 10,374 requests. Parent sessions $561.36 (58.2%), subagents $402.51 (41.8%).

Ranked by size. The first three items are ordinary work.

| # | Item | Dollars | Share | Kind | Avoidable part (estimated) and what avoids it |
|---|---|---|---|---|---|
| 1 | Re-reading the conversation on every request (cache reads) | $301.08 | 31.2% | ordinary work, measured | — |
| 2 | Writing new content to the cache (and uncached input) | $268.28 | 27.8% | ordinary work, estimated (measured writes less the separately listed items) | — |
| 3 | Model output: replies, tool calls, thinking | $263.26 | 27.3% | ordinary work, measured | — |
| 4 | Returning to a session after its cache expired (93 times, median gap 10.9 h) | $96.96 | 10.1% | avoidable; spend measured | at most $74.10 on the returning requests only (later re-reads of the old context not counted), by starting a fresh session (`/clear`) when the old context is not needed |
| 5 | Resuming a finished subagent after its 5-min cache expired (19 times, median gap 10 min) | $17.99 | 1.9% | avoidable; spend measured | $17.30, by resuming within 5 minutes |
| 6 | Tool list or system prompt changed mid-session (14 times, median gap 1 min) | $5.19 | 0.5% | avoidable; spend measured | $5.07, by keeping tools and system prompt fixed within a session |
| 7 | Cache TTL changed between two requests seconds apart (5 times, median gap 0 s) | $4.73 | 0.5% | avoidable; spend measured | $4.64, by a harness change: one TTL for consecutive requests |
| 8 | Subagent start-up context written again on each spawn (issue #112089) (152 spawns) | $3.34 | 0.3% | avoidable; spend estimated | $0.37, by a harness change: a cache breakpoint after the start-up blocks |
| 9 | Cache rebuilt after compaction (5 times, median gap 2 min) | $1.24 | 0.1% | ordinary work, measured | — |
| 10 | Model switched mid-session (1 time, median gap 4 min) | $1.07 | 0.1% | avoidable; spend measured | $1.04, by switching at the start of a session or after a break |
| 11 | Cache miss with no identified cause (1 time, median gap 20 min) | $0.74 | 0.1% | ordinary work (not counted as avoidable) | — |

The avoidable figures together are at most **$102.52 (10.6%)**, each under its own assumption. Of these, tools, model or TTL changed mid-session (items 6, 7, 10): 20 cache misses, $10.75. Items 4–7 and 9–11 count the tokens re-written after a cache miss, at the write price. Item 8 is not a cache miss: it is the estimated start-up blocks written on every subagent's first request. Items 1–11 add up to the total.

What this says, for this machine only:

- **Most usage is the cost of doing the work.** Re-reading a growing conversation (31.2%), writing what is new (27.8%) and the model's output (27.3%) are the three largest items. In parent sessions the longest tenth of sessions (12 of 115, 106 requests or more) account for 54.5% of parent dollars; in subagents, spawns with more than 50 turns (33 of 152) account for 48.9% of subagent dollars.
- **The largest avoidable item is returning to an old session.** 93 times a session was continued after its cache had expired (median gap 10.9 h). The context before the return was a median 135,281 tokens. The return re-wrote a median 71,917 tokens and read a median 25,643 from cache (the part still cached, such as the system prompt). In 18 of the 93, Claude Code had compacted the idle session during the gap, so the return wrote only the compacted context.
- **Subagents are a smaller story than they first looked.** They are 41.8% of usage. The largest avoidable subagent item, resuming them late, is $17.30 (4.3% of subagent dollars); the start-up re-write is $0.37.

## Usage allowance

What Anthropic's documentation says, read on 2026-12-08:

- Claude Code's cost page says the dollar figure in `/usage` is computed locally from tokens at list price and that for Pro, Max and Ultra subscribers "the session cost figure isn't relevant for billing purposes". Subscribers see plan usage bars and a breakdown instead. Under "Why usage climbs in a long session" it says each message "re-reads that history at the cached token rate", and that after a break the cache has expired and the full context is processed again. ([Manage costs effectively](https://code.claude.com/docs/en/costs))
- The Help Center lists what affects usage: message length, attachment size, current conversation length, tool use, model choice, effort level and multi-step tasks. It says "Content in projects is cached and counts less against your limits when reused", "Caches expire after a period of inactivity", and "If you come back to a project after a long break, your first message counts that content in full again." ([Usage limit best practices](https://support.claude.com/en/articles/9797557-usage-limit-best-practices))
- Limits are a five-hour session limit and weekly limits, shared across Claude and Claude Code. ([How do usage and length limits work?](https://support.claude.com/en/articles/11647753-understanding-usage-and-length-limits); [Use Claude Code with your Pro, Max, or Ultra plan](https://support.claude.com/en/articles/11145838-using-claude-code-with-your-max-plan))
- None of these pages gives a conversion from tokens or dollars to a share of the allowance, or a weight per token type.

So this tool uses list-price dollars as a **proxy**. It can tell a subscription user which items are large relative to each other, under the assumption that the plan weighs token types roughly as the price list does (the docs support the direction: history is re-read at the cached rate). It cannot tell what share of the five-hour or weekly limit any item used.

## A. Parent sessions

### Bill (measured)

$561.36, 918,440,010 tokens.

| Token type | Dollars | Tokens |
|---|---|---|
| Uncached input | $0.16 | 22,124 |
| 5-minute cache write | $13.22 | 2,190,003 |
| 1-hour cache write | $239.75 | 24,264,279 |
| Cache read | $173.25 | 886,638,378 |
| Output | $134.98 | 5,325,226 |

- By model: claude-opus-5-5 $309.72 (3,386 requests), claude-fable-5-2 $147.72 (763), claude-fable-5-1 $78.50 (401), claude-sonnet-5-5 $25.42 (719).
- By request source: main thread $543.09 (5,147 requests), Agent SDK $18.17 (121), no request record $0.09 (1).
- Cache TTL on parent requests: 1 h on 5,263, 5 min on 5, not recorded on 1.

### Context growth (spend, not waste)

Requests per session: median 20 (p25 8, p75 51).

| Request | Median cache read (tokens) |
|---|---|
| 1 | 26,927 |
| 2–10 | 63,795 |
| 11–50 | 121,532 |
| 51–100 | 198,920 |
| 101–250 | 205,869 |
| 251–500 | 356,462 |
| 501+ | 213,210 |

| Requests per session | Sessions | Dollars | Share of parent $ | Median per session |
|---|---|---|---|---|
| 1–10 | 34 | $14.54 | 2.6% | $0.24 |
| 11–50 | 51 | $106.32 | 18.9% | $1.25 |
| 51–100 | 18 | $134.39 | 23.9% | $6.29 |
| 101–250 | 10 | $157.39 | 28.0% | $13.93 |
| 251–500 | 1 | $57.92 | 10.3% | $57.92 |
| 501+ | 1 | $90.79 | 16.2% | $90.79 |

Cache reads on requests after the first cost $172.78 (30.8% of parent dollars): $123.82 re-reads context the session built up, $48.96 re-reads the first request's prefix (split estimated).

### Mid-session cache misses (counts and tokens measured; causes inferred from records)

115 misses, 11,268,847 tokens re-written, $106.79 more than cache reads would have cost. 93 of them had a gap longer than the TTL.

| Cause (first match in the fixed order) | Misses | Extra $ over a read | Median gap | Of these, gap > TTL |
|---|---|---|---|---|
| Gap > TTL | 65 | $76.16 | 10.9 h | 65 |
| Compaction | 19 | $8.40 | 5.2 h | 18 |
| Tools/system changed | 19 | $8.75 | 176 s | 5 |
| Model changed | 6 | $8.13 | 18.5 h | 5 |
| Cache TTL changed from 5 min to 1 h | 5 | $4.64 | 6 s | 0 |
| Unexplained | 1 | $0.72 | 1,223 s | 0 |

The summary groups these differently: any miss with a gap longer than the TTL counts as "returning after the cache expired" (93), because the cache had expired whatever else changed; the other causes in the summary count only misses within the TTL. A miss on a request without a request record would be "cause unknown (TTL not recorded)"; there were none here.

### Returning after the cache expired: the fair comparison

| Gap | Misses | Tokens re-written | Dollars spent |
|---|---|---|---|
| under 15 min | 0 | 0 | $0.00 |
| 15–60 min | 0 | 0 | $0.00 |
| 1–2 h | 18 | 1,369,634 | $14.65 |
| 2–8 h | 24 | 2,779,630 | $26.33 |
| 8–24 h | 24 | 2,491,272 | $23.85 |
| 24–72 h | 13 | 1,425,179 | $17.45 |
| 72 h or more | 14 | 1,845,769 | $14.68 |

Gap median 10.9 h (p25 2.5 h, p75 36.8 h). Per return: context before the return, median 135,281 tokens (p25 89,780, p75 237,706); re-written, median 71,917 (p25 45,709, p75 126,738); read from cache, median 25,643 (p25 25,527, p75 29,016).

**Idle compaction.** In 18 of the 93 returns, Claude Code compacted the session during the gap, a median 55.2 minutes after the previous request (p25 55.1, p75 55.5). The prompt-caching docs say Claude Code can compact an idle session on the 1-hour TTL. Those returns wrote only the compacted context: median 41,842 tokens, $8.20 in total. The compaction summary requests themselves are not recorded and not counted.

The returns cost $96.96. Against what? A user coming back after hours has three choices:

1. **Continue** (what happened): the context is written to the cache again, except the part still cached.
2. **Compact first**: per the [prompt-caching docs](https://code.claude.com/docs/en/prompt-caching) ("Compacting the conversation"), after a break the summary request reads the history uncached, so this does not avoid the cost; it only makes later requests smaller.
3. **Start fresh** (`/clear` or a new session): the first request writes only the start-up context, and the old context is lost.

For comparison, had the cache still been warm, the returns without a compaction in the gap would have cost $86.93 less. The tool reports the avoidable part against choice 3: **at most $74.10, on the returning requests only**. Per return it is the tokens re-written minus what a fresh session's first request would have written (this session's first prompt minus the cache read on the return), at the write price. It assumes the old context was not needed later. It does not count later re-reads of the old context, which a fresh session would also avoid, so it is not the whole saving of `/clear`. The records cannot say whether the old context was needed, so this is an upper bound for the returning requests.

### Cache TTL changed between two requests

In these 5 cases one main-thread request wrote the context with a 5-minute TTL and the next, 6 seconds later (median), used 1-hour cache breakpoints, which missed. Per the platform prompt-caching docs ("Mixing different TTLs", https://platform.claude.com/docs/en/build-with-claude/prompt-caching), a hit on a 5-minute entry does not count if a 1-hour cache_control block after it is a miss, so the context was written twice: 435,639 tokens, $4.64 more than a cache read. All 5 followed a return after the cache expired or after an idle compaction, and all were in Claude Code 2.1.309 to 2.1.318. A harness change (one TTL for consecutive requests of a conversation) would avoid it, assuming the second request would then have read the first one's entry.

### The 1-hour cache TTL (estimated)

On a subscription, Claude Code gives the main conversation a 1-hour TTL by default ([docs](https://code.claude.com/docs/en/prompt-caching), "Which TTL each request gets"). Here its write premium cost $89.91. 258 requests came 5–60 minutes after the previous one and read the cache; with a 5-minute TTL they would have written it, about $362.78 more (an upper bound). Net: the 1-hour TTL saved up to $272.87.

## B. What fills the context (estimated, by tokens, not dollars)

For each session and spawn, every request's prompt is split into the start-up context and what was added since. Growth between two requests is measured; it is attributed to the previous request's output (measured tokens) and to the content recorded in between (tool results by tool, attachments, prompts; bytes ÷ bytes per token). 10,355 of 10,374 requests covered, 1,592,793,989 prompt tokens.

Bytes per token are calibrated per source on request pairs whose added content came from that source only (at least 2,000 bytes, at least 30 pairs): Bash 2.16 (2,415 pairs), Read 2.26 (260), WebSearch 2.35 (68), harness messages 2.36 (34), WebFetch 2.49 (30). Other sources use the global 2.64 (measured on subagent first requests).

Check: attributed ÷ measured growth = 0.98. The shortfall goes to "not attributed". 62 images and documents were not sized.

Model output carried into the next prompt: 1.05 tokens of growth per output token, over 1,331 request pairs with almost nothing else added. So output (thinking included) appears to be carried in full here; if part of it were dropped from later prompts, this would be under 1.

| Source | Share of all prompt tokens sent | Share of growth |
|---|---|---|
| Tool results: Bash | 28.4% | 36.7% |
| Start-up context (system prompt, tools, CLAUDE.md, first message) | 24.7% | 0.0% |
| Model output (replies, tool calls, thinking) | 22.6% | 32.8% |
| Tool results: Read | 6.6% | 15.1% |
| Context carried over after compaction or a rewrite | 6.6% | 0.0% |
| Not attributed | 3.1% | 5.0% |
| Attachments | 2.7% | 3.4% |
| Harness messages | 2.4% | 2.4% |
| Tool results: WebSearch | 0.6% | 1.9% |
| Tool results: mcp-tool-1 | 0.6% | 0.2% |
| Tool results: other-tool-1 | 0.5% | 0.4% |
| Tool results: WebFetch | 0.4% | 1.2% |
| Your prompts | 0.3% | 0.3% |

Tool results together: 37.6% of prompt tokens. "Share of all prompt tokens sent" weighs content by how many later requests carry it. Shares are of tokens, not dollars (most of these tokens are cache reads). MCP and custom tool names are replaced by placeholders.

## C. Subagents

### Bill (measured)

$402.51, 687,642,241 tokens: uncached input $0.04, 5-minute cache write $146.36, cache read $127.83, output $128.28. First requests $26.33 (152 requests); later turns $376.18 (4,953 requests).

### Context growth (spend, not waste)

| Turns per spawn | Spawns | Dollars | Share of subagent $ | Median per spawn |
|---|---|---|---|---|
| 1–5 | 9 | $2.44 | 0.6% | $0.01 |
| 6–10 | 25 | $22.96 | 5.7% | $0.74 |
| 11–25 | 41 | $77.15 | 19.2% | $1.45 |
| 26–50 | 44 | $103.27 | 25.7% | $2.04 |
| 51–100 | 28 | $140.76 | 35.0% | $4.60 |
| 101+ | 5 | $55.92 | 13.9% | $11.16 |

Cache reads on later turns: $127.59 (31.7% of subagent dollars): $90.16 own context, $37.44 first-request prefix (split estimated).

### Mid-run cache misses

23 misses, 3,620,266 tokens re-written, $18.13 more than cache reads. 19 were a finished subagent resumed after its 5-minute cache expired (median gap 605 s, $17.30); 4 were compaction ($0.83).

- Resuming within 5 minutes would avoid $17.30. A fresh subagent instead of the resume would save at most $15.23 and lose the context.
- 1-hour TTL on all subagent writes (estimated): saves $16.63, premium $77.43, net −$60.80.
- 1-hour TTL on the finishing request only (estimated): net −$244.42, because per the [prompt-caching docs](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) ("Mixing different TTLs") the whole prompt would be billed as a 1-hour write.

### Hand-back, duplicate reads, endings

- 151 spawns handed back a report: median 2,589 report tokens (estimated) for a median spawn of 2,585,644 tokens ($1.82); median 1,030 spawn tokens per report token. Spend, not waste.
- Duplicate `Read` calls: 17 reads already made by the parent before the spawn (~$1.14), 80 already made by an earlier sibling (~$9.32). Not counted as avoidable: passing the content down in the brief also costs tokens.
- Endings: hand-back 150 ($390.52), final text without the hand-back tool 1 ($0.84), probably still running 1 ($11.16). One more subagent file has no recorded request; it is not a spawn in these counts and is not listed.

## D. Start-up context written again on each spawn, compared with issue #112089

| Measure | Issue | This machine |
|---|---|---|
| First requests | 3,133 (issue) | 152 |
| First-request cache read, median | 25,318 (issue) | 0 (p75 18,675) |
| First-request cache write, median | 66,826 (issue) | 31,916 overall; 39,574 with read = 0 (88 spawns); 20,965 with read > 0 (64 spawns) |
| Start-up blocks | ~117 KB (issue) | median 12,959 bytes; median 5,155 tokens (estimated) |
| Controlled pairs | 684 (issue) | 12, all in the same session |
| Second request of a pair: read / write | ~25–29K / ~66–68K (issue) | median 19,509 / 21,850; 0 of 12 read the start-up blocks |
| Warm predecessor within 5 min | 18.8% (issue) | 7.9% (12) with the predecessor's reply back; 38.2% (58) including in-flight siblings |
| Warm predecessor within 1 h | 37.5% (issue) | 15.8% (24); 45.4% (69) including in-flight siblings |

The start-up blocks written on all first requests come to 629,487 tokens, $3.34 (estimated). A cache breakpoint after them would save $0.37 in the conservative case (12 spawns), and $2.24 in a wider scenario that also needs a 1-hour TTL, whose premium makes it a net −$12.90.

**The tool confirms the issue's mechanism:** no first request had a cache breakpoint before the brief, and 0 of 12 controlled pairs read the start-up blocks from cache. The size differs: start-up blocks here are a median 12,959 bytes against about 117 KB on the issue author's machine, and most siblings here ran in parallel, where a breakpoint would not help. On a machine with a large start-up context and sequential spawns, the issue's figures are the better guide.

Self-check of the start-up estimate: a least-squares fit gives 0.416 tokens per byte for start-up text against 0.385 for the brief, so splitting by byte share undercounts start-up tokens by 9.0%.

## Limits

- One machine, one heavy user, 2026-10-17 to 2026-12-08; 142 of 152 subagent spawns in one project. Read the percentages as rough; they do not generalise.
- Dollars are API list prices and a proxy for allowance (see above).
- Estimates: the avoidable figures, the start-up token split, the context-fill shares, report and duplicate-read tokens (from bytes per token), and the split of the write item.
- Not priced: requests with no recorded response; side requests that leave no record (compaction summaries and other helper requests).
- Miss causes are inferred from records (compaction markers, request `base`/`keep`, tools/system shape, model, TTL, how the previous reply ended) and assigned in a fixed order. Without request records the TTL is not known and no TTL-dependent cause is assigned.
