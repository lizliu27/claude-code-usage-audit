# Local results: one Mac

Run: `python3 usage_audit.py` at **2026-12-09 16:00 UTC** (the tool prints its run time). Every figure below comes from that one run's output. Figures marked "(issue)" are quoted from issue [#112089](https://github.com/anthropics/claude-code/issues/112089); figures marked "(commenter)" are quoted from a comment on it. Python 3.9.6. All dates are UTC.

Transcripts keep growing while sessions run, so a later run gives slightly different numbers. At this run one subagent was still running; the tool lists it under endings as "probably still running" ($1.92).

**Dollars** are API list prices per model from https://platform.claude.com/docs/en/about-claude/pricing (retrieved 2026-12-07), each token type priced separately. They are a proxy for how fast a subscription allowance goes, not a share of it: see [Usage allowance](#usage-allowance).

**Not priced:** 240 requests with no recorded response (233 in parent sessions, 7 in subagents; aborted or failed, possibly billed), and side requests that leave no record in the transcripts, such as compaction summary calls.

## The summary

117 parent sessions and 154 subagent spawns, 2026-10-17 to 2026-12-09: **$979.22** recorded, 1,620,472,683 tokens, 10,494 requests. Parent sessions $570.80 (58.3%), subagents $408.42 (41.7%).

Ranked by size. The first three items are ordinary work.

| # | Item | Dollars | Share | Kind | Avoidable part (estimated) and what avoids it |
|---|---|---|---|---|---|
| 1 | Re-reading the conversation on every request (cache reads) | $303.66 | 31.0% | ordinary work, measured | — |
| 2 | Writing new content to the cache (and uncached input) | $271.51 | 27.7% | ordinary work, estimated (measured writes less the separately listed items) | — |
| 3 | Model output: replies, tool calls, thinking | $266.58 | 27.2% | ordinary work, measured | — |
| 4 | Returning to a session after its cache expired (98 times, median gap 11.9 h) | $103.11 | 10.5% | avoidable; spend measured | at most $78.13 on the returning requests only (later re-reads of the old context not counted), by starting a fresh session (`/clear`) when the old context is not needed |
| 5 | Resuming a finished subagent after its 5-min cache expired (19 times, median gap 10 min) | $17.99 | 1.8% | avoidable; spend measured | $17.30, by resuming within 5 minutes |
| 6 | Tool list or system prompt changed mid-session (14 times, median gap 1 min) | $5.19 | 0.5% | avoidable; spend measured | $5.07, by keeping tools and system prompt fixed within a session |
| 7 | Cache TTL changed between two requests seconds apart (5 times, median gap 0 s) | $4.73 | 0.5% | avoidable; spend measured | $4.64, by a harness change: one TTL for consecutive requests |
| 8 | Subagent start-up context written again on each spawn (issue #112089) (154 spawns) | $3.40 | 0.3% | avoidable; spend estimated | $0.37, by a harness change: a cache breakpoint after the start-up blocks |
| 9 | Cache rebuilt after compaction (5 times, median gap 2 min) | $1.24 | 0.1% | ordinary work, measured | — |
| 10 | Model switched mid-session (1 time, median gap 4 min) | $1.07 | 0.1% | avoidable; spend measured | $1.04, by switching at the start of a session or after a break |
| 11 | Cache miss with no identified cause (1 time, median gap 20 min) | $0.74 | 0.1% | ordinary work (not counted as avoidable) | — |

The avoidable figures together are at most **$106.55 (10.9%)**, each under its own assumption. Of these, tools, model or TTL changed mid-session (items 6, 7, 10): 20 cache misses, $10.75. Items 4–7 and 9–11 count the tokens re-written after a cache miss, at the write price. Item 8 is not a cache miss: it is the estimated start-up blocks written on every subagent's first request. Items 1–11 add up to the total.

What this says, for this machine only:

- **Most usage is the cost of doing the work.** Re-reading a growing conversation (31.0%), writing what is new (27.7%) and the model's output (27.2%) are the three largest items. In parent sessions the longest tenth of sessions (12 of 117, 106 requests or more) account for 53.7% of parent dollars; in subagents, spawns with more than 50 turns (33 of 154) account for 48.4% of subagent dollars.
- **The largest avoidable item is returning to an old session.** 98 times a session was continued after its cache had expired (median gap 11.9 h). The context before the return was a median 135,064 tokens. The return re-wrote a median 71,188 tokens and read a median 26,031 from cache (the part still cached, such as the system prompt). In 19 of the 98, Claude Code had compacted the idle session during the gap, so the return wrote only the compacted context.
- **Subagents are a smaller story than they first looked.** They are 41.7% of usage. The largest avoidable subagent item, resuming them late, is $17.30 (4.2% of subagent dollars); the start-up re-write is $0.37.

## Usage allowance

What Anthropic's documentation says, read on 2026-12-08:

- Claude Code's cost page says the dollar figure in `/usage` is computed locally from tokens at list price and that for Pro, Max and Ultra subscribers "the session cost figure isn't relevant for billing purposes". Subscribers see plan usage bars and a breakdown instead. Under "Why usage climbs in a long session" it says each message "re-reads that history at the cached token rate", and that after a break the cache has expired and the full context is processed again. ([Manage costs effectively](https://code.claude.com/docs/en/costs))
- The Help Center lists what affects usage: message length, attachment size, current conversation length, tool use, model choice, effort level and multi-step tasks. It says "Content in projects is cached and counts less against your limits when reused", "Caches expire after a period of inactivity", and "If you come back to a project after a long break, your first message counts that content in full again." ([Usage limit best practices](https://support.claude.com/en/articles/9797557-usage-limit-best-practices))
- Limits are a five-hour session limit and weekly limits, shared across Claude and Claude Code. ([How do usage and length limits work?](https://support.claude.com/en/articles/11647753-understanding-usage-and-length-limits); [Use Claude Code with your Pro, Max, or Ultra plan](https://support.claude.com/en/articles/11145838-using-claude-code-with-your-max-plan))
- None of these pages gives a conversion from tokens or dollars to a share of the allowance, or a weight per token type.

So this tool uses list-price dollars as a **proxy**. It can tell a subscription user which items are large relative to each other, under the assumption that the plan weighs token types roughly as the price list does (the docs support the direction: history is re-read at the cached rate). It cannot tell what share of the five-hour or weekly limit any item used.

## A. Parent sessions

### Bill (measured)

$570.80, 923,399,411 tokens.

| Token type | Dollars | Tokens |
|---|---|---|
| Uncached input | $0.16 | 22,234 |
| 5-minute cache write | $13.22 | 2,190,003 |
| 1-hour cache write | $247.21 | 24,820,404 |
| Cache read | $174.04 | 890,996,819 |
| Output | $136.17 | 5,369,951 |

- By model: claude-opus-5-5 $310.08 (3,389 requests), claude-fable-5-2 $156.12 (791), claude-fable-5-1 $78.50 (401), claude-sonnet-5-5 $26.08 (736).
- By request source: main thread $552.53 (5,195 requests), Agent SDK $18.17 (121), no request record $0.09 (1).
- Cache TTL on parent requests: 1 h on 5,311, 5 min on 5, not recorded on 1.

### Context growth (spend, not waste)

Requests per session: median 20 (p25 8, p75 51).

| Request | Median cache read (tokens) |
|---|---|
| 1 | 26,927 |
| 2–10 | 63,624 |
| 11–50 | 121,448 |
| 51–100 | 195,974 |
| 101–250 | 205,260 |
| 251–500 | 356,462 |
| 501+ | 213,210 |

| Requests per session | Sessions | Dollars | Share of parent $ | Median per session |
|---|---|---|---|---|
| 1–10 | 35 | $14.77 | 2.6% | $0.23 |
| 11–50 | 52 | $108.70 | 19.0% | $1.24 |
| 51–100 | 18 | $140.85 | 24.7% | $6.57 |
| 101–250 | 10 | $157.76 | 27.6% | $14.12 |
| 251–500 | 1 | $57.92 | 10.1% | $57.92 |
| 501+ | 1 | $90.79 | 15.9% | $90.79 |

Cache reads on requests after the first cost $173.56 (30.4% of parent dollars): $124.20 re-reads context the session built up, $49.35 re-reads the first request's prefix (split estimated).

### Mid-session cache misses (counts and tokens measured; causes inferred from records)

120 misses, 11,672,942 tokens re-written, $112.87 more than cache reads would have cost. 98 of them had a gap longer than the TTL.

| Cause (first match in the fixed order) | Misses | Extra $ over a read | Median gap | Of these, gap > TTL |
|---|---|---|---|---|
| Gap > TTL | 69 | $81.94 | 10.9 h | 69 |
| Compaction | 20 | $8.70 | 5.3 h | 19 |
| Tools/system changed | 19 | $8.75 | 176 s | 5 |
| Model changed | 6 | $8.13 | 18.5 h | 5 |
| Cache TTL changed from 5 min to 1 h | 5 | $4.64 | 6 s | 0 |
| Unexplained | 1 | $0.72 | 1,223 s | 0 |

The summary groups these differently: any miss with a gap longer than the TTL counts as "returning after the cache expired" (98), because the cache had expired whatever else changed; the other causes in the summary count only misses within the TTL. A miss on a request without a request record would be "cause unknown (TTL not recorded)"; there were none here.

### Returning after the cache expired: the fair comparison

| Gap | Misses | Tokens re-written | Dollars spent |
|---|---|---|---|
| under 15 min | 0 | 0 | $0.00 |
| 15–60 min | 0 | 0 | $0.00 |
| 1–2 h | 18 | 1,369,634 | $14.65 |
| 2–8 h | 24 | 2,779,630 | $26.33 |
| 8–24 h | 26 | 2,616,611 | $25.85 |
| 24–72 h | 15 | 1,630,953 | $20.43 |
| 72 h or more | 15 | 1,918,751 | $15.85 |

Gap median 11.9 h (p25 2.7 h, p75 36.1 h). Per return: context before the return, median 135,064 tokens (p25 89,834, p75 223,995); re-written, median 71,188 (p25 46,327, p75 126,464); read from cache, median 26,031 (p25 25,466, p75 29,016).

**Idle compaction.** In 19 of the 98 returns, Claude Code compacted the session during the gap, a median 55.2 minutes after the previous request (p25 55.1, p75 55.5). The prompt-caching docs say Claude Code can compact an idle session on the 1-hour TTL. Those returns wrote only the compacted context: median 41,126 tokens, $8.51 in total. The compaction summary requests themselves are not recorded and not counted.

The returns cost $103.11. Against what? A user coming back after hours has three choices:

1. **Continue** (what happened): the context is written to the cache again, except the part still cached.
2. **Compact first**: per the [prompt-caching docs](https://code.claude.com/docs/en/prompt-caching) ("Compacting the conversation"), after a break the summary request reads the history uncached, so this does not avoid the cost; it only makes later requests smaller.
3. **Start fresh** (`/clear` or a new session): the first request writes only the start-up context, and the old context is lost.

For comparison, had the cache still been warm, the returns without a compaction in the gap would have cost $92.70 less. The tool reports the avoidable part against choice 3: **at most $78.13, on the returning requests only**. Per return it is the tokens re-written minus what a fresh session's first request would have written (this session's first prompt minus the cache read on the return), at the write price. It assumes the old context was not needed later. It does not count later re-reads of the old context, which a fresh session would also avoid, so it is not the whole saving of `/clear`. The records cannot say whether the old context was needed, so this is an upper bound for the returning requests.

### Cache TTL changed between two requests

In these 5 cases one main-thread request wrote the context with a 5-minute TTL and the next, 6 seconds later (median), used 1-hour cache breakpoints, which missed. Per the platform prompt-caching docs ("Mixing different TTLs", https://platform.claude.com/docs/en/build-with-claude/prompt-caching), a hit on a 5-minute entry does not count if a 1-hour cache_control block after it is a miss, so the context was written twice: 435,639 tokens, $4.64 more than a cache read. All 5 followed a return after the cache expired or after an idle compaction, and all were in Claude Code 2.1.309 to 2.1.318. A harness change (one TTL for consecutive requests of a conversation) would avoid it, assuming the second request would then have read the first one's entry.

### The 1-hour cache TTL (estimated)

On a subscription, Claude Code gives the main conversation a 1-hour TTL by default ([docs](https://code.claude.com/docs/en/prompt-caching), "Which TTL each request gets"). Here its write premium cost $92.70. 260 requests came 5–60 minutes after the previous one and read the cache; with a 5-minute TTL they would have written it, about $365.43 more (an upper bound). Net: the 1-hour TTL saved up to $272.73. (The premium and the warm-cache comparison above are both $92.70 in this run; they are different quantities.)

## B. What fills the context (estimated, by tokens, not dollars)

For each session and spawn, every request's prompt is split into the start-up context and what was added since. Growth between two requests is measured; it is attributed to the previous request's output (measured tokens) and to the content recorded in between (tool results by tool, attachments, prompts; bytes ÷ bytes per token). 10,475 of 10,494 requests covered, 1,607,033,102 prompt tokens.

Bytes per token are calibrated per source on request pairs whose added content came from that source only (at least 2,000 bytes, at least 30 pairs): Bash 2.16 (2,444 pairs), Read 2.25 (270), WebSearch 2.35 (71), harness messages 2.36 (34), WebFetch 2.49 (30). Other sources use the global 2.64 (measured on subagent first requests).

Check: attributed ÷ measured growth = 0.98. The shortfall goes to "not attributed". 62 images and documents were not sized.

Model output carried into the next prompt: 1.05 tokens of growth per output token, over 1,349 request pairs with almost nothing else added. So output (thinking included) appears to be carried in full here; if part of it were dropped from later prompts, this would be under 1.

| Source | Share of all prompt tokens sent | Share of growth |
|---|---|---|
| Tool results: Bash | 28.2% | 36.6% |
| Start-up context (system prompt, tools, CLAUDE.md, first message) | 24.8% | 0.0% |
| Model output (replies, tool calls, thinking) | 22.6% | 32.8% |
| Tool results: Read | 6.8% | 15.3% |
| Context carried over after compaction or a rewrite | 6.7% | 0.0% |
| Not attributed | 3.0% | 5.0% |
| Attachments | 2.7% | 3.3% |
| Harness messages | 2.4% | 2.4% |
| Tool results: WebSearch | 0.6% | 1.9% |
| Tool results: mcp-tool-1 | 0.6% | 0.2% |
| Tool results: other-tool-1 | 0.5% | 0.4% |
| Tool results: WebFetch | 0.4% | 1.2% |
| Your prompts | 0.3% | 0.3% |

Sources under 0.3% of prompt tokens are left out of this table; the tool prints them. Tool results together: 37.6% of prompt tokens. "Share of all prompt tokens sent" weighs content by how many later requests carry it. Shares are of tokens, not dollars (most of these tokens are cache reads). MCP and custom tool names are replaced by placeholders.

## C. Subagents

### Bill (measured)

$408.42, 697,073,272 tokens: uncached input $0.04, 5-minute cache write $148.35, cache read $129.62, output $130.41. First requests $26.72 (154 requests); later turns $381.69 (5,023 requests).

### Context growth (spend, not waste)

| Turns per spawn | Spawns | Dollars | Share of subagent $ | Median per spawn |
|---|---|---|---|---|
| 1–5 | 9 | $2.44 | 0.6% | $0.01 |
| 6–10 | 25 | $22.96 | 5.6% | $0.74 |
| 11–25 | 41 | $77.15 | 18.9% | $1.45 |
| 26–50 | 46 | $108.23 | 26.5% | $2.04 |
| 51–100 | 28 | $140.76 | 34.5% | $4.60 |
| 101+ | 5 | $56.86 | 13.9% | $11.81 |

Cache reads on later turns: $129.38 (31.7% of subagent dollars): $91.40 own context, $37.98 first-request prefix (split estimated).

### Mid-run cache misses

23 misses, 3,620,266 tokens re-written, $18.13 more than cache reads. 19 were a finished subagent resumed after its 5-minute cache expired (median gap 605 s, $17.30); 4 were compaction ($0.83).

- Resuming within 5 minutes would avoid $17.30. A fresh subagent instead of the resume would save at most $15.23 and lose the context.
- 1-hour TTL on all subagent writes (estimated): saves $16.63, premium $78.63, net −$62.00.
- 1-hour TTL on the finishing request only (estimated): net −$247.19, because per the [prompt-caching docs](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) ("Mixing different TTLs") the whole prompt would be billed as a 1-hour write.

### Hand-back, duplicate reads, endings

- 152 spawns handed back a report: median 2,555 report tokens (estimated) for a median spawn of 2,604,794 tokens ($1.88); median 1,045 spawn tokens per report token. Spend, not waste.
- Duplicate `Read` calls: 19 reads already made by the parent before the spawn (~$1.30), 86 already made by an earlier sibling (~$9.89). Not counted as avoidable: passing the content down in the brief also costs tokens.
- Endings: hand-back 152 ($405.66), final text without the hand-back tool 1 ($0.84), probably still running 1 ($1.92). One more subagent file has no recorded request; it is not a spawn in these counts and is not listed.

## D. Start-up context written again on each spawn, compared with issue #112089

| Measure | Issue | This machine |
|---|---|---|
| First requests | 3,133 (issue) | 154 |
| First-request cache read, median | 25,318 (issue) | 0 (p75 18,409) |
| First-request cache write, median | 66,826 (issue) | 31,968 overall; 39,574 with read = 0 (90 spawns); 20,965 with read > 0 (64 spawns) |
| Start-up blocks | ~117 KB (issue) | median 13,036 bytes; median 5,155 tokens (estimated) |
| Controlled pairs | 684 (issue) | 12, all in the same session |
| Second request of a pair: read / write | ~25–29K / ~66–68K (issue) | median 19,509 / 21,850; 0 of 12 read the start-up blocks |
| Warm predecessor within 5 min | 18.8% (issue) | 7.8% (12) with the predecessor's reply back; 37.7% (58) including in-flight siblings |
| Warm predecessor within 1 h | 37.5% (issue) | 15.6% (24); 44.8% (69) including in-flight siblings |

The start-up blocks written on all first requests come to 641,704 tokens, $3.40 (estimated). A cache breakpoint after them would save $0.37 in the conservative case (12 spawns), and $2.24 in a wider scenario that also needs a 1-hour TTL, whose premium makes it a net −$13.13.

**The tool confirms the issue's mechanism:** no first request had a cache breakpoint before the brief, and 0 of 12 controlled pairs read the start-up blocks from cache. The size differs: start-up blocks here are a median 13,036 bytes against about 117 KB on the issue author's machine, and most siblings here ran in parallel, where a breakpoint would not help. On a machine with a large start-up context and sequential spawns, the issue's figures are the better guide.

Self-check of the start-up estimate: a least-squares fit gives 0.414 tokens per byte for start-up text against 0.385 for the brief, so splitting by byte share undercounts start-up tokens by 8.5%.

### The start-up blocks one by one: where should the breakpoint go?

A commenter on the issue found that the block after the rules block (it carries git status) often differs from the previous sibling's: 301 of 2,124 pairs for their main agent type, 111 of 331 for another, 140 of 179 for general-purpose (commenter). With prefix matching, a breakpoint just before the brief would then miss, while one at the end of the rules block (CLAUDE.md files and memory index) would not depend on git status. They had not tested it. The tool now compares the leading blocks one by one.

**Which block is which.** The leading blocks are plain text blocks with no structural marker, and their sizes overlap, so the tool assigns roles by position only, and only when a first message has exactly 3 leading blocks: 1 = rules, 2 = git status, 3 = commit attribution (the order the issue describes). Here 142 of 154 first messages have 3 leading blocks; 6 have 2, 5 have 1, 1 has none. With fewer blocks it is not known which one is missing, so those spawns are compared only as a whole. Blocks are compared by SHA-256 in memory; no block text, hash or branch name is printed.

**Two pairings**, both within 5 minutes (first request to first request) and with the predecessor's first response already back:

- *Strict* (the one behind the figures above): the most recent earlier spawn in the same session with the same model, tools and system, request params and identical leading blocks. Every block matches by construction, so this pairing hides exactly the pairs where a block differed.
- *Loose* (the commenter's): the most recent earlier spawn in the same session with the same agent type and model. Tools, params and blocks may differ; that is what is counted.

| Pairing | Agent type | Pairs | Tools/system differ | Both 3 blocks | Rules block same | Git-status block same | Attribution same | All blocks same |
|---|---|---|---|---|---|---|---|---|
| Strict | general-purpose | 12 | 0 of 12 | 12 of 12 | 12 of 12 | 12 of 12 | 12 of 12 | 12 of 12 |
| Loose | general-purpose | 25 | 3 of 25 | 25 of 25 | 25 of 25 | 15 of 25 | 25 of 25 | 15 of 25 |

Measured. All pairs here are general-purpose; no other agent type had a pair. Request params never differed.

**Avoidable start-up write by breakpoint position** (estimated, same method as the figures above: estimated start-up tokens by byte share, priced as the difference between a 5-minute write and a read):

| Breakpoint | Needs identical | Strict pairing | Loose pairing |
|---|---|---|---|
| (a) just before the brief | tools, system, params and every leading block | 63,689 tokens, $0.37 (12 pairs) | 63,689 tokens, $0.37 (12 pairs) |
| (b) at the end of the rules block | tools, system, params and the rules block (3-block pairs only); saves only the rules block's share of start-up bytes | 54,872 tokens, $0.32 (12 pairs) | 100,054 tokens, $0.61 (22 pairs) |

(a) under both pairings equals the existing conservative figure ($0.37 over 12 spawns), so the new comparison agrees with it.

**What this machine says about the commenter's point.** In the loose pairing the git-status block differed from the previous sibling's in 10 of 25 pairs (40%), the rules block in 0 of 25, and tools or system in 3 of 25. So of the 25 pairs, a breakpoint at the end of the rules block would have qualified in 22, one just before the brief in 12, and the estimate is higher for (b): 100,054 against 63,689 tokens, $0.61 against $0.37. That points the same way as the commenter's counts. It is a small sample: 25 pairs of one agent type, on a machine where almost all spawns are in one project, and both figures are well under a dollar. When every block matches, (b) saves less than (a) (strict pairing: 54,872 against 63,689 tokens), because it leaves git status and attribution out of the cache. Neither position was tested live here.

## Limits

- One machine, one heavy user, 2026-10-17 to 2026-12-09; 144 of 154 subagent spawns in one project. Read the percentages as rough; they do not generalise.
- Dollars are API list prices and a proxy for allowance (see above).
- Estimates: the avoidable figures, the start-up token split, the context-fill shares, report and duplicate-read tokens (from bytes per token), and the split of the write item.
- Not priced: requests with no recorded response; side requests that leave no record (compaction summaries and other helper requests).
- Miss causes are inferred from records (compaction markers, request `base`/`keep`, tools/system shape, model, TTL, how the previous reply ended) and assigned in a fixed order. Without request records the TTL is not known and no TTL-dependent cause is assigned.
- Start-up block roles are assigned by position, valid only for first messages with exactly 3 leading blocks. On another Claude Code version or setup the order may differ; the tool cannot check that without reading block text.
