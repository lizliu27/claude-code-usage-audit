# claude-code-usage-audit

[中文说明](README.zh-CN.md)

What is eating your Claude Code usage?

`usage_audit.py` reads your local Claude Code transcripts and shows where your usage goes: parent sessions and subagents, ranked by size. Each item is labelled either **ordinary work** (the cost of doing the work) or **avoidable**, and every avoidable item names the change of habit or harness change that would avoid it, and the assumption behind that figure. It is one Python file, standard library only. It only reads files; nothing leaves your machine.

## Run it

One line, no clone (needs `curl` and Python 3.8 or later):

```
curl -fsSL https://raw.githubusercontent.com/lizliu27/claude-code-usage-audit/main/usage_audit.py | python3 - --share
```

If you do not want to pipe code from the internet into an interpreter, download the file, read it, then run it:

```
curl -fsSLO https://raw.githubusercontent.com/lizliu27/claude-code-usage-audit/main/usage_audit.py
less usage_audit.py
python3 usage_audit.py --share
```

The script only reads files. It has no network code; only `curl` above uses the network, to fetch the script. You can check this yourself: `grep -nE '^(import|from) ' usage_audit.py` lists every module it imports, all from the standard library (`argparse`, `bisect`, `glob`, `hashlib`, `json`, `os`, `re`, `statistics`, `sys`, `collections`, `datetime`), and none of them is a network module.

`--share` prints only the short summary to post (see [Share your results](#share-your-results)). Leave it out for the full report. From a clone, run `python3 usage_audit.py`.

By default it reads `~/.claude/projects`. Options:

```
--projects-dir DIR    read transcripts from DIR instead of ~/.claude/projects
--since YYYY-MM-DD    report only sessions and spawns whose first request is on or after
                      this UTC date (earlier spawns still count as predecessors and
                      first readers)
--json                print JSON instead of text (the share summary is in "share_block")
--share               print only the share summary: a few lines that are safe to paste
```

Tests: `python3 -m unittest discover -s tests` (synthetic transcripts only).

## What it reports

The text output starts with one ranked summary, then the detail:

- **Summary.** Total recorded usage, the split between parent sessions and subagents, and the items ranked by size, each labelled ordinary work or avoidable. The items add up to the total: re-reading the conversation (cache reads), writing new content, model output, and each kind of cache re-write (returning after the cache expired, a subagent resumed late, tools or model or cache TTL changed mid-session, compaction), plus the subagent start-up re-write from issue [#112089](https://github.com/anthropics/claude-code/issues/112089).
- **A. Parent sessions.** Bill by token type, model and request source; context growth (cache read per request by position, cost by session length, share of the longest sessions); mid-session cache misses by cause; returns after the cache expired by gap; what the 1-hour cache TTL costs and saves.
- **B. What fills the context.** Which sources make up the prompt of every request: start-up context, tool results by tool, model output, attachments, your prompts. Built-in tool names are shown; MCP and custom tool names are replaced by `mcp-tool-1`, `other-tool-1` and so on.
- **C. Subagents.** Bill, context growth, mid-run misses, hand-back size, duplicate file reads, how spawns ended.
- **D. Subagent start-up context.** The measurement from issue #112089: every spawn writes the same start-up blocks to the cache again. It also compares the start-up blocks one by one with the previous sibling's (rules, git status, commit attribution) and estimates the saving for a cache breakpoint just before the brief and for one at the end of the rules block.

The project began as a subagent-only measurement prompted by issue #112089; on the machine below, subagents turned out to be under half the usage, and most of what was avoidable sat in the parent sessions, which every Claude Code user has.

## Findings on one machine

One heavy user's machine, 117 parent sessions and 154 subagent spawns from 2026-10-17 to 2026-12-09, run at 2026-12-09 16:00 UTC. All figures are from [RESULTS-local.md](RESULTS-local.md), which has the full tables.

Recorded usage: $979.22 at API list prices. Parent sessions 58.3%, subagents 41.7%.

| # | Item | Share | Kind | Avoidable part (estimated) |
|---|---|---|---|---|
| 1 | Re-reading the conversation on every request | 31.0% | ordinary work | — |
| 2 | Writing new content to the cache | 27.7% | ordinary work | — |
| 3 | Model output | 27.2% | ordinary work | — |
| 4 | Returning to a session after its cache expired (98 times, median gap 11.9 h) | 10.5% | avoidable | at most $78.13 on the returning requests only (later re-reads not counted), by starting fresh when the old context is not needed |
| 5 | Resuming a finished subagent after its 5-min cache expired | 1.8% | avoidable | $17.30, by resuming within 5 minutes |
| 6 | Tool list or system prompt changed mid-session | 0.5% | avoidable | $5.07, by keeping tools and system prompt fixed within a session |
| 7 | Cache TTL changed between two requests seconds apart | 0.5% | avoidable | $4.64, by a harness change |
| 8 | Subagent start-up context written again (issue #112089) | 0.3% | avoidable | $0.37, by a harness change |

Smaller items (compaction, a model switch, one unexplained miss) are 0.1% each. The avoidable figures together are at most $106.55 (10.9%), each under its own assumption.

What this says, for this machine only:

- **Most usage is the cost of doing the work.** The longest tenth of parent sessions account for 53.7% of parent dollars. Long sessions re-read a large context on every request. That is spend, not waste.
- **The largest avoidable item is coming back to an old session.** After a gap longer than the cache TTL (1 hour on almost all main-thread requests here), the next request writes the context again, except the part still cached. Here the context before a return was a median 135,064 tokens; the return re-wrote a median 71,188 and read a median 26,031 from cache. In 19 of the 98 returns Claude Code had compacted the idle session during the gap, so the return wrote only the compacted context. Compacting by hand after a break does not help: per the docs, the summary request then reads the history uncached. Starting fresh does help on the returning request, if the old context is no longer needed. The tool reports that saving as an upper bound, because the records cannot tell whether the old context was needed; it does not count later re-reads, which a fresh start would also avoid.
- **A small harness item showed up:** five times, a request wrote the context with a 5-minute TTL and the next one, seconds later, used 1-hour cache breakpoints, which missed, so the context was written again. The platform rule "Mixing different TTLs" explains why the 5-minute entry did not count. All five followed a return after the cache expired or an idle compaction, in Claude Code 2.1.309 to 2.1.318.
- **The 1-hour TTL itself pays off here:** its write premium cost $92.70 and it saved up to $272.73 more than that (estimated).
- **Tool results are the largest part of what is re-sent:** 37.6% of prompt tokens (Bash alone 28.2%), then the start-up context 24.8% and model output 22.6% (estimated, by tokens, not dollars).
- **The subagent start-up re-write from issue #112089 is real here, and small.** The tool confirms the issue's mechanism: no first request had a cache breakpoint before the brief, and none of 12 controlled pairs read the start-up blocks from cache. The size differs: start-up blocks here are a median 13,036 bytes, against about 117 KB on the issue author's machine, and most siblings here ran in parallel, where a breakpoint would not help. On a machine with a large start-up context and sequential spawns, the issue's figures are the better guide.
- **Where the breakpoint goes (from a comment on the issue).** Compared one by one with the previous sibling (same session, agent type and model, within 5 minutes), the rules block (CLAUDE.md files and memory index) matched in 25 of 25 pairs and the git-status block in 15 of 25. Estimated saving with a breakpoint just before the brief: 63,689 tokens, $0.37 (12 pairs); at the end of the rules block: 100,054 tokens, $0.61 (22 pairs). That points the same way as the commenter's counts, on a small sample; neither position was tested live. See [RESULTS-local.md](RESULTS-local.md#the-start-up-blocks-one-by-one-where-should-the-breakpoint-go).

## Usage allowance: what the dollars mean

Most Claude Code users are on a subscription and care about how fast the allowance goes, not dollars. What Anthropic's documentation says (read 2026-12-08):

- The dollar figure in `/usage` is computed locally from tokens at list price, and for Pro, Max and Ultra subscribers "the session cost figure isn't relevant for billing purposes". Under "Why usage climbs in a long session", the same page says each message "re-reads that history at the cached token rate" ([Manage costs effectively](https://code.claude.com/docs/en/costs)).
- Usage depends on message length, attachment size, current conversation length, tool use, model, effort level and multi-step tasks. "Content in projects is cached and counts less against your limits when reused", "Caches expire after a period of inactivity", and "If you come back to a project after a long break, your first message counts that content in full again" ([Usage limit best practices](https://support.claude.com/en/articles/9797557-usage-limit-best-practices)).
- Plans have a five-hour session limit and weekly limits, shared between Claude and Claude Code ([How do usage and length limits work?](https://support.claude.com/en/articles/11647753-understanding-usage-and-length-limits)).
- No page gives a conversion from tokens or dollars to a share of the allowance.

So the dollars here are a **proxy**. They can show which items are large relative to each other, assuming the plan weighs token types roughly as the price list does (the docs confirm the direction: history is re-read "at the cached token rate", per the [costs page](https://code.claude.com/docs/en/costs)). They cannot show what share of your five-hour or weekly limit an item used. For that, Claude Code's own `/usage` shows plan usage bars and a breakdown.

## How the numbers are defined

Short definitions; [RESULTS-local.md](RESULTS-local.md) and the comments in `usage_audit.py` have the detail.

- **Dollars.** Tokens of each type (uncached input, 5-minute cache write, 1-hour cache write, cache read, output) times the API list price per model, from the [pricing page](https://platform.claude.com/docs/en/about-claude/pricing) as retrieved 2026-12-07. The Haiku 5.5 rate above 100K-token prompts and the 1.1x rate for `inference_geo=us` are applied. Fast mode, batch, negotiated and subscription pricing are not modelled. Models not in the price table are counted but not priced.
- **Recorded usage.** Every request with a recorded response, in parent session transcripts (`<project>/*.jsonl`) and subagent transcripts (`<project>/<session>/subagents/agent-*.jsonl`).
- **Cache miss.** A request whose cache read is below half of the previous request's prompt (prompts of 2,000 tokens or more). Re-written tokens are the previous prompt minus this read, at most this request's cache writes plus uncached input. In the summary, each miss's re-written tokens are priced at the write price; the section tables also give the extra cost over a cache read. Causes are inferred in a fixed order: compaction, model changed, tools/system changed, cause unknown (no request record, so the TTL is not known), resumed after finishing, earlier messages changed, gap longer than the TTL, cache TTL changed from 5 minutes to 1 hour, unexplained. In the summary, any miss with a gap longer than the TTL counts as "returning after the cache expired".
- **Returning after the cache expired, avoidable part.** Per return: the re-written tokens minus what a fresh session's first request would have written (this session's first prompt minus the cache read on the return), at the write price. It covers the returning request only: what starting fresh would have saved on it, if the old context was not needed. Later re-reads of the old context are not counted. Returns after an idle compaction are listed separately and left out of the "had the cache been warm" comparison.
- **What fills the context.** Growth between two requests is measured; it is attributed to the previous output (measured tokens) and to the content recorded in between (bytes divided by bytes per token, calibrated per source on request pairs that added content from one source only, else the ratio measured on subagent first requests). Shares are of tokens, not dollars. The tool prints how much of the measured growth this attributes; the rest is shown as "not attributed".
- **Start-up tokens.** Byte sizes of the start-up blocks, the brief and the rest of a subagent's first request are measured; the token count is split by byte share, with a least-squares self-check.

## Privacy

What the code does (checked against `usage_audit.py`):

- It reads files under the projects directory and writes nothing. It has no network code; it imports only standard-library modules for files, JSON, hashing, regular expressions, statistics, sorting and dates.
- The output holds only counts, token numbers, dollars, UTC dates, built-in agent type and tool names (such as `general-purpose`, `Read`, `Bash`), Claude model names, Claude Code version numbers, and structural labels such as record types and cache breakpoint positions.
- Transcript text, file paths and project names are never printed. Projects appear as `project-1`, `project-2`; custom agent types as `custom-1`; MCP and custom tool names as `mcp-tool-1`, `other-tool-1`; model IDs that are not plain `claude-<family>-<version>` names as `other-model`. Version strings and breakpoint positions of an unexpected shape appear as `other`.
- File paths are compared only as SHA-256 hashes in memory (to find duplicate reads), and so are the start-up blocks of each subagent's first message (to compare them with the previous sibling's); the hashes are not printed.
- If the projects directory is missing, the error message does not repeat the path.

The text, `--json` and `--share` outputs follow the same rules. Read the output before you share it all the same.

## Limits

- One machine, one heavy user, 2026-10-17 to 2026-12-09, most subagent spawns in one project. Read the percentages as rough; the result does not generalise.
- Dollars are API list prices, used as a proxy for allowance (see above).
- Estimates: every avoidable figure, the start-up token split, the context-fill shares, report and duplicate-read token counts.
- Requests with no recorded response (aborted or failed, possibly billed) are counted but not priced. Side requests that leave no record in the transcripts, such as compaction summary calls, are not included.
- The 1-hour TTL conclusions rest on the documented billing rules, not on a live test.
- The code is written for Python 3.8 or later, but it has not been run on Python 3.8 itself. The results here are from Python 3.9.6.
- Only versions of Claude Code that write per-request records (`api-request`, `api-request-blob`) give the full analysis. Without them, the miss causes and the start-up section are limited: the cache TTL is not known, so no TTL-dependent cause is assigned and such misses are listed as "cause unknown (TTL not recorded)". Older versions that stored subagent turns inside the main session file are not covered.

## Share your results

One machine proves little: the answer depends on how long your sessions run, how often you come back to old ones, and how you use subagents. If you run the tool, please post your numbers in an issue on this repository. If your start-up context is large and you spawn subagents one after another, a comment on [issue #112089](https://github.com/anthropics/claude-code/issues/112089) with the start-up line would help there too.

The easiest way is `--share` (or the one-line command under [Run it](#run-it)). It prints a few lines: recorded usage and its split, the shares of the three ordinary items, the share in the longest sessions, returns after the cache expired and what a fresh start would save, late subagent resumes, other avoidable misses, the start-up re-write from issue #112089 and how often each start-up block matched the previous sibling's, and what the context is made of. The same block ends the normal text output. It holds only numbers, UTC dates and the repo link. Where a figure cannot be computed on your machine (no request bodies recorded, models not in the price table, no spawns), it says "n/a" and why, instead of a zero.

Sample, from the run above:

```
Claude Code usage audit (https://github.com/lizliu27/claude-code-usage-audit)
- Run 2026-12-09 16:00 UTC. Dollars are API list prices, a proxy: plans do not publish allowances in dollars or tokens.
- Recorded usage: $979.22 over 117 parent sessions and 154 subagent spawns, 2026-10-17 to 2026-12-09
- Split: parent sessions 58.3%, subagents 41.7%
- Ordinary work: re-reading context 31.0%, writing new context 27.7%, model output 27.2%
- Longest tenth of parent sessions: 53.7% of parent spend; subagent spawns over 50 turns: 48.4% of subagent spend
- Returns to a session after its cache expired: 98 (median gap 11.9 h), 10.5% of usage
- Of those, saved on the returning requests alone by starting a fresh session instead (if the old context was not needed; later re-reads not counted): at most $78.13
- Subagents resumed after their 5-min cache expired: 19, $17.30 avoidable by resuming sooner
- Other avoidable cache misses (tools, model or TTL changed mid-session): 20, $10.75
- Subagent start-up re-write avoidable with a cache breakpoint (anthropics/claude-code#112089): $0.37 over 12 spawns
- Start-up blocks vs previous sibling (same session, type and model, within 5 min): 25 pairs, rules block same in 25 of 25, git status in 15 of 25; avoidable (estimated) with a breakpoint before the brief 63,689 tokens, at the end of the rules block 100,054 tokens
- Median subagent start-up context: 13,036 bytes (about 5,155 tokens)
- Context sent, by source (estimated, share of tokens): tool results 37.6%, start-up 24.8%, model output 22.6%
```

If you post more than the block, share numbers only. Do not paste transcript text, paths or project names. The tool does not print them, but check what you paste.

## License

MIT. See [LICENSE](LICENSE).
