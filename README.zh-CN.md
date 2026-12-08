# subagent-tax（中文说明）

[English](README.md)

你在 Claude Code 里派出去的子代理（subagent），钱都花在哪了？

`subagent_tax.py` 读你电脑上的 Claude Code 对话记录，算出子代理花了多少 token、按官方标价折合多少美元，以及其中有多少是换个习惯或改一下 Claude Code 本身就能省下的。只有一个 Python 文件，只用标准库。它只读文件，不联网，数据不出你的电脑。

## 怎么跑

一行命令，不用克隆仓库（需要 `curl` 和 Python 3.8 或更高版本）：

```
curl -fsSL https://raw.githubusercontent.com/lizliu27/subagent-tax/main/subagent_tax.py | python3 - --share
```

不想把网上的代码直接交给解释器跑，就先下载、读一遍，再运行：

```
curl -fsSLO https://raw.githubusercontent.com/lizliu27/subagent-tax/main/subagent_tax.py
less subagent_tax.py
python3 subagent_tax.py --share
```

这个脚本只读文件，没有任何联网代码；上面只有 `curl` 用到网络，用来下载脚本本身。你可以自己核对：`grep -nE '^(import|from) ' subagent_tax.py` 会列出它导入的全部模块，都是标准库（`argparse`、`glob`、`hashlib`、`json`、`os`、`re`、`statistics`、`sys`、`collections`、`datetime`），没有一个是联网用的。

`--share` 只输出一小段可以直接贴出去的摘要（见下面「欢迎分享你的结果」）。去掉它就是完整报告。克隆了仓库的话，直接 `python3 subagent_tax.py`。

默认读 `~/.claude/projects`。可选参数：

- `--projects-dir 目录`：换一个目录读
- `--since YYYY-MM-DD`：只统计这一天（UTC）及以后开始的子代理和主会话
- `--json`：输出 JSON（分享摘要在 `share_block` 字段里）
- `--share`：只输出分享摘要，几行字，可以放心贴出去

`--share` 的输出示例（这台机器，2026-12-08 13:37 UTC；摘要本身是英文，方便和别人的结果对比）：

```
subagent-tax results (https://github.com/lizliu27/subagent-tax)
- Run 2026-12-08 13:37 UTC. Dollars are API list prices, not what a subscription costs.
- Subagent spawns: 150, 2026-10-17 to 2026-12-08
- Subagent spend: $388.36, 41.2% of all spend recorded in local transcripts
- Spawns with more than 50 turns: 32 of 150, 47.8% of subagent dollars
- Subagents resumed after their 5-min cache expired: 18, $15.76 extra, 4.1% of subagent dollars
- Start-up context re-write avoidable with a cache breakpoint (anthropics/claude-code#112089): $0.37 over 12 spawns
- Median start-up context per spawn: 12,901 bytes (about 5,155 tokens)
```

这次运行比下面「在一台机器上的结果」晚一天，记录又多了一些，所以数字略有不同；下面的结果仍以 [RESULTS-local.md](RESULTS-local.md) 为准。

## 来由

Claude Code 的 [issue #112089](https://github.com/anthropics/claude-code/issues/112089) 测到：每派一个子代理，它都要把同一份开场内容（CLAUDE.md、记忆索引、git 状态）重新写一遍缓存，在作者的机器上每次约 5 万 token，因为子代理的任务说明前面没有缓存断点。这个工具先重复了这项测量，后来扩展成：子代理的全部花费里，哪些是正常干活，哪些本可以省。

## 在一台机器上的结果

一位重度用户的一台机器，2026-10-17 到 2026-12-07（约 7 周），135 个子代理。数字全部来自 [RESULTS-local.md](RESULTS-local.md)（2026-12-07 13:51 UTC 那次运行）。

| 项目 | 数字 | 类型 |
|---|---|---|
| 子代理花费 | $331.63，占本地记录总花费的 38.1% | 实测 |
| 超过 50 轮的子代理 | 135 个里 31 个，花掉子代理费用的 53.9% | 实测 |
| 子代理干完活后隔了 5 分钟以上又被叫回来，缓存已过期 | 18 次，多花 $15.76（子代理费用的 4.8%） | 实测，原因按记录推断 |
| issue 说的开场内容重写 | 可省约 $0.25 | 估算 |
| 子代理全部改用 1 小时缓存 | 净亏 $46.44 | 估算 |
| 只在最后一次请求用 1 小时缓存 | 净亏 $190.53 | 估算 |

大白话：

- **大头是长任务一轮轮重读自己越来越长的上下文。** 这是干活本身的成本，不是浪费。
- **能省的不到子代理费用的 5%。** 最大一笔是子代理交完报告、隔了 5 分钟以上又被叫回来：缓存已经过期，整段上下文要重新写。5 分钟内叫回来就不会这样。
- **issue 说的问题在这台机器上确实存在，但钱很少。** 机制一样，可这里的开场内容只有约 12.7 KB（issue 作者那边约 117 KB），而且这里的子代理大多是同时派出去的，加断点也帮不上。所以只省 $0.25。开场内容大、子代理一个接一个派的机器，应该以 issue 的数字为准。
- **两种改成 1 小时缓存的办法在这里都亏钱。** 省下的重写费，抵不过 1 小时缓存更贵的写入价。

## 隐私

这些都对照代码核过：

- 只读文件，不写文件，没有任何联网代码。
- 输出里只有：次数、token 数、美元、UTC 日期、内置子代理类型名（如 `general-purpose`）、Claude 模型名、Claude Code 版本号，以及记录类型、缓存断点位置这类结构标签。
- 对话内容、文件路径、项目名一律不输出（文本、`--json`、`--share` 三种输出都一样）。项目显示成 `project-1`、`project-2`；自定义子代理类型显示成 `custom-1`；认不出的模型名显示成 `other-model`。
- 文件路径只在内存里以 SHA-256 哈希比较（用来找重复读文件），哈希也不输出。

## 局限

- 只有一台机器、约 135 个子代理，其中 125 个来自同一个项目。百分比只能粗看，不能推广到别人。
- 美元是 API 标价，不是订阅用户实际付的钱。
- 开场内容的 token 数是按字节比例估的。
- 没有返回记录的请求（中断或失败，可能也收了钱）只计数不计价；压缩上下文时的总结请求等不留记录的请求没算进去。
- 1 小时缓存的结论依据的是官方文档写的计费规则，没有实际测过。
- 代码按 Python 3.8+ 写，但没在 3.8 上跑过；这里的结果用的是 Python 3.9.6。
- 只有会写逐次请求记录的 Claude Code 版本才能做完整分析。

## 欢迎分享你的结果

结果取决于你的开场内容有多大、你怎么派子代理。一台机器说明不了什么。跑完以后，欢迎把数字贴到 [issue #112089](https://github.com/anthropics/claude-code/issues/112089) 或本仓库的 issue 里。

最省事的是用 `--share`（或上面「怎么跑」里的那一行命令）。它只输出几行：子代理个数和日期范围、子代理花了多少钱及占总花费的比例、超过 50 轮的子代理占多少、缓存过期后又被叫回来的次数和多花的钱、issue 说的开场内容重写能省多少，以及开场内容的中位大小。普通文本输出的最后也有同一段。里面只有数字、UTC 日期和仓库链接。你的机器上算不出来的数字（没有逐次请求记录、模型不在价格表里、没有子代理），会写 "n/a" 并说明原因，不会写成 0。

如果还想多贴别的，只贴数字。不要贴对话内容、路径或项目名。工具不会输出这些，但贴之前还是看一眼。

## 许可

MIT，见 [LICENSE](LICENSE)。
