# subagent-tax

[中文说明](README.zh-CN.md)

Where does your Claude Code subagent spend go?

`subagent_tax.py` reads your local Claude Code transcripts and reports what subagents cost, in tokens and in list-price dollars, and how much of that cost a change of habit or a harness change could avoid. It is one Python file, standard library only. It only reads files; nothing leaves your machine.

## Run it

One line, no clone (needs `curl` and Python 3.8 or later):

```
curl -fsSL https://raw.githubusercontent.com/lizliu27/subagent-tax/main/subagent_tax.py | python3 - --share
```

If you do not want to pipe code from the internet into an interpreter, download the file, read it, then run it:

```
curl -fsSLO https://raw.githubusercontent.com/lizliu27/subagent-tax/main/subagent_tax.py
less subagent_tax.py
python3 subagent_tax.py --share
```

The script only reads files. It has no network code; only `curl` above uses the network, to fetch the script. You can check this yourself: `grep -nE '^(import|from) ' subagent_tax.py` lists every module it imports, all from the standard library (`argparse`, `glob`, `hashlib`, `json`, `os`, `re`, `statistics`, `sys`, `collections`, `datetime`), and none of them is a network module.

`--share` prints only the short summary to post (see [Share your results](#share-your-results)). Leave it out for the full report. From a clone, run `python3 subagent_tax.py`.

By default it reads `~/.claude/projects`. Options:

```
--projects-dir DIR    read transcripts from DIR instead of ~/.claude/projects
--since YYYY-MM-DD    report only spawns and parent sessions whose first request is on
                      or after this UTC date (earlier spawns still count as predecessors
                      and first readers)
--json                print JSON instead of text (the share summary is in "share_block")
--share               print only the share summary: a few lines that are safe to paste
```

Tests: `python3 -m unittest discover -s tests` (synthetic transcripts only).

## Background

The tool grew out of Claude Code issue [#112089](https://github.com/anthropics/claude-code/issues/112089) (a copy is in [docs/issue-112089.md](docs/issue-112089.md)). The issue measured that every subagent writes the same start-up context (CLAUDE.md files, memory index, git status) to the prompt cache again on its first request, about 50K tokens per spawn on the author's machine, because there is no cache breakpoint before the subagent's brief. It proposed a breakpoint at the end of the shared start-up blocks.

The first version of this tool repeated that measurement. The second version asks the wider question: of everything subagents cost, what is ordinary work and what could be avoided?

## Sample output

An excerpt from a run at 2026-12-08 13:37 UTC (the full output has seven sections and ends with the share summary):

```
subagent-tax  (run at 2026-12-08 13:37 UTC; all dates UTC)
========================================================================
Subagent spawns: 150 (2026-10-17 to 2026-12-08)
...
B. Where the subagent spend goes
------------------------------------------------------------------------
1. Bill [spend recorded in local transcripts, measured (tokens x list price)]
  subagents $388.36, 662,024,528 tokens
     by type: input $0.04 (10,050 tok), write_5m $141.34 (26,145,513 tok), write_1h $0.00 (0 tok), read $122.95 (630,151,188 tok), output $124.03 (5,717,777 tok)
  ...
  subagent share of spend recorded in local transcripts: 41.2% of dollars, 42.1% of tokens
...
  option resume within 5 min [estimated; user habit]: 18 resumes, 3,126,162 tokens, $15.76 (4.1% of subagent $)
  option 1h TTL on all subagent writes [estimated; harness change]: saves $15.09, 1h premium on remaining writes $75.39, net $-60.30
...
Summary to share (safe to paste: numbers, UTC dates and the repo link only)
========================================================================
subagent-tax results (https://github.com/lizliu27/subagent-tax)
- Run 2026-12-08 13:37 UTC. Dollars are API list prices, not what a subscription costs.
- Subagent spawns: 150, 2026-10-17 to 2026-12-08
- Subagent spend: $388.36, 41.2% of all spend recorded in local transcripts
- Spawns with more than 50 turns: 32 of 150, 47.8% of subagent dollars
- Subagents resumed after their 5-min cache expired: 18, $15.76 extra, 4.1% of subagent dollars
- Start-up context re-write avoidable with a cache breakpoint (anthropics/claude-code#112089): $0.37 over 12 spawns
- Median start-up context per spawn: 12,901 bytes (about 5,155 tokens)
```

The findings below come from an earlier run (2026-12-07 13:51 UTC) recorded in [RESULTS-local.md](RESULTS-local.md). The numbers differ slightly because transcripts keep growing while sessions run.

## Findings on one machine

One heavy user's machine, 135 subagent spawns from 2026-10-17 to 2026-12-07 (about 7 weeks), run at 2026-12-07 13:51 UTC. All figures are from [RESULTS-local.md](RESULTS-local.md).

| Item | Figure | Kind |
|---|---|---|
| Subagent spend | $331.63, 38.1% of the spend recorded in local transcripts (parent sessions: $538.42) | measured (tokens x list price) |
| Spawns with more than 50 turns | 31 of 135 spawns, 53.9% of subagent dollars | measured |
| Cache reads on turns after the first | $113.55, 34.2% of subagent dollars | measured; split into own context ($80.01) and first-request prefix ($33.54) is estimated |
| Resuming a finished subagent after its 5-minute cache expired | 18 resumes, 3,126,162 tokens re-written, $15.76 extra (4.8% of subagent dollars) | tokens measured; cause inferred from records |
| Start-up context re-write (the issue's item) | 51,534 tokens, $0.25, with a cache breakpoint before the brief | estimated |
| 1-hour cache TTL on all subagent writes | saves $15.09, costs $61.53, net -$46.44 | estimated |
| 1-hour cache TTL on the finishing request only | net -$190.53 | estimated |

What this says, for this machine only:

- **Most subagent spend is long runs re-reading their own growing context.** That is the cost of doing the work. It is spend, not waste.
- **Under 5% of subagent spend was avoidable.** The largest avoidable item was resuming a finished subagent after a median gap of 607 seconds, when its 5-minute cache had expired. Resuming within 5 minutes avoids it. Starting a fresh subagent instead avoids only part of it: the new spawn pays its own first-request write and loses the context.
- **The issue's mechanism reproduces here; its size does not.** No first request had a cache breakpoint before the brief, and 0 of 10 controlled pairs read the start-up blocks from cache. But the start-up blocks here are a median 12,690 bytes, against about 117 KB on the issue author's machine, and most siblings here ran in parallel, where a breakpoint would not help. So the saving here is $0.25. On a machine with a large start-up context and sequential spawns, the issue's numbers are the better guide.
- **Two 1-hour TTL fixes both lose money here.** A 1-hour TTL on all subagent writes saves less than its write premium costs. A 1-hour TTL on the finishing request only is worse: per the prompt-caching docs ("Mixing different TTLs"), a hit on a 5-minute entry does not count when a later 1-hour breakpoint misses, so the whole prompt would be billed as a 1-hour write.

Duplicate file reads between subagents (about $8.54) are reported but not counted as avoidable, because passing the content down in the brief also costs tokens.

## How the numbers are defined

Short definitions; [RESULTS-local.md](RESULTS-local.md) and the comments in `subagent_tax.py` have the detail.

- **Dollars.** Tokens of each type (uncached input, 5-minute cache write, 1-hour cache write, cache read, output) times the API list price per model, from the [pricing page](https://platform.claude.com/docs/en/about-claude/pricing) as retrieved 2026-12-07. The Haiku 5.5 rate above 100K-token prompts and the 1.1x rate for `inference_geo=us` are applied. Fast mode, batch, negotiated and subscription pricing are not modelled. Models not in the price table are counted but not priced.
- **Spend recorded in local transcripts.** Every request with a recorded response, in subagent transcripts (`<project>/<session>/subagents/agent-*.jsonl`) and parent session transcripts (`<project>/*.jsonl`).
- **Mid-run cache miss.** A turn after the first whose cache read is below half of the previous turn's prompt (prompts of 2,000 tokens or more). Re-written tokens are the previous prompt minus this read. Extra dollars are the cost above what a cache read would have cost. Each miss gets the first matching cause in a fixed order: compaction, model changed, tools/system changed, resumed after finishing, earlier messages changed, gap longer than the TTL, unexplained.
- **Start-up tokens.** The byte sizes of the start-up blocks, the brief and the rest of the first request are measured. The token count of the start-up blocks is estimated by splitting the first request's tokens by byte share. A least-squares self-check says this undercounts start-up tokens by about 8%.
- **Avoidable start-up write.** Only spawns whose identical-prefix predecessor was in the same session, had its first response back, and started at most 5 minutes earlier. The avoidable part is the estimated start-up tokens moved from cache write to cache read.
- **1-hour TTL options.** Saved re-writes minus the extra cost of writing at the 1-hour price.

## Privacy

What the code does (checked against `subagent_tax.py`):

- It reads files under the projects directory and writes nothing. It has no network code; it imports only standard-library modules for files, JSON, hashing, regular expressions, statistics and dates.
- The output holds only counts, token numbers, dollars, UTC dates, built-in agent type names (such as `general-purpose`, `Explore`, `Plan`), Claude model names, Claude Code version numbers, and structural labels such as record types and cache breakpoint positions.
- Transcript text, file paths and project names are never printed. Projects appear as `project-1`, `project-2` and so on. Custom agent types appear as `custom-1`, `custom-2`. Model IDs that are not plain `claude-<family>-<version>` names appear as `other-model`. Version strings and breakpoint positions of an unexpected shape appear as `other`.
- File paths are compared only as SHA-256 hashes in memory (to find duplicate reads); the hashes are not printed.
- If the projects directory is missing, the error message does not repeat the path.

The text, `--json` and `--share` outputs follow the same rules. Read the output before you share it all the same.

## Limits

- One machine, about 135 spawns, 125 of them from one project. Read the percentages as rough; the result does not generalise.
- Dollars are API list prices. They are not what a subscription user pays.
- Start-up token figures, report sizes and duplicate-read tokens are estimates from byte sizes.
- Requests with no recorded response (aborted or failed, possibly billed) are counted but not priced. Compaction summary calls and other side requests that leave no record in the transcripts are not included.
- The 1-hour TTL conclusions rest on the documented billing rules, not on a live test.
- The code is written for Python 3.8 or later, but it has not been run on Python 3.8 itself. The results here are from Python 3.9.6.
- Only versions of Claude Code that write per-request records (`api-request`, `api-request-blob`) give the full analysis. Without them the start-up section is limited. Older versions that stored subagent turns inside the main session file are not covered.

## Share your results

The answer depends on how large your start-up context is and how you spawn subagents (in parallel or one after another, how often you resume them). One machine proves little. If you run the tool, please post your numbers in a comment on [issue #112089](https://github.com/anthropics/claude-code/issues/112089) or in an issue on this repository.

The easiest way is `--share` (or the one-line command under [Run it](#run-it)). It prints a few lines with the figures to compare across machines: spawn count and dates, subagent dollars and their share of all spend, the share in spawns with more than 50 turns, resumes after the cache expired, the start-up re-write the issue is about, and the median start-up context size. The same block ends the normal text output. It holds only numbers, UTC dates and the repo link. Where a figure cannot be computed on your machine (no request bodies recorded, models not in the price table, no spawns), it says "n/a" and why, instead of a zero.

If you post more than the block, share numbers only. Do not paste transcript text, paths or project names. The tool does not print them, but check what you paste.

## License

MIT. See [LICENSE](LICENSE).
