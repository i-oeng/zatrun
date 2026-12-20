# Demo video (2:56)

Posted in the Build Weekend Submission topic: https://t.me/zcashkz/595/1672

Real payments on Zcash testnet, nothing mocked (never `FAKE_PAY=1`). The only cut inside the screen footage is one block wait, labelled on screen ("cut 31 s: waiting for one block"); nothing is sped up.

| Time | Scene | On screen |
|---|---|---|
| 0:00 | Opening, on camera | What zatrun is, the problem (agents pay on public chains or with cards), the solution |
| 0:42 | Providers | Claude Code with the five zatrun MCP tools lists three live providers: `xixi` (own GPU, qwen3:8b, 10000 zats), `overpay-2` (12000) and `overpay` (15000), both reselling Overpay's inference API |
| 0:56 | Pay per job | A Russian translation on the GPU provider: 402 Payment Required (10000 zats, memo = job id), one shielded payment, the block wait cut, the provider verifies in its own wallet, the answer and the txid |
| 1:30 | Explorer | The same payment on testnet.zecblock.com: block, time and fee only; "All amounts, senders, and recipients are encrypted" |
| 1:40 | Provider dashboard | overpay-2's own wallet: 13 jobs sold on prepaid credit for 0.00156 TAZ, next to the $0.000261 Overpay charged for them, about 2 s a job |
| 1:59 | Owner dashboard | The watch-only wallet from the agent's viewing key: every payment with its memo; it cannot spend |
| 2:11 | Close, on camera | Payments are checked in each provider's own light wallet; what was built before and during the weekend |

The paid job: `job-5d5de1ae818238e8`, 10000 zats, block 4,765,495, txid `18d1d3da8909eaead80be56d39e49601618733f29643c5dc274bad01a1ee99c4`.

Why the credit jobs are shown from the dashboard and not live: during recording on Dec 20, Overpay's inference API refused every model with `upstream_unavailable`, so the prepaid credit path is shown through the 13 credit jobs overpay-2 sold on Dec 19 and 20, read from its own wallet.

How it was made: the screen part was captured with ffmpeg from a live Claude Code session (replies limited to the zatrun tools), captions added with ffmpeg; face and voice recorded in OBS over it; four spoken slips cut, then compressed to 6.3 MB.

Dashboards (on the provider host):

```bash
cd ~/zbuild/zatrun
WALLET=~/zbuild/wallets/provider-c DEVTOOL=~/zbuild/zcash-devtool/target/release/zcash-devtool python3 dashboard.py
WALLET=~/zbuild/wallets/agent-watch DEVTOOL=~/zbuild/zcash-devtool/target/release/zcash-devtool python3 dashboard.py
```
