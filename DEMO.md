# Demo script (3 minutes, real testnet payments)

Before recording:

- On xixi: `~/zbuild/run-providers.sh` (providers `xixi`, `overpay`, `overpay-2`), and check each `/info`.
- Agent wallet has at least 0.1 TAZ spendable.
- Rename `accounts.json` to `accounts.old.json` (it keeps the old credit keys). With no credit anywhere, step 2 pays per job and step 3 makes a fresh deposit.
- Open Claude Code in the repo; the `zatrun` MCP server is approved. Never use `FAKE_PAY=1` (no mocked features).
- English prompts read better on screen; deepseek-chat translates Kazakh well, llama-3.3-70b less so.

| Time | Show | Say |
|---|---|---|
| 0:00 | Title, one line | Agents pay for compute; on public chains every payment shows who bought what from whom. zatrun: each job is paid in shielded ZEC, the memo is the job id. |
| 0:20 | Prompt: "List the zatrun providers." | Three providers, live prices, addresses pinned in the registry. Two sell the same model at different prices. |
| 0:35 | Prompt: "Translate 'The invoice is paid. Thank you.' into Kazakh with deepseek/deepseek-chat on the cheapest provider, at most 13000 zats." | The agent picks `overpay-2` (12000), gets the 402 with a `zcash:` link anyone can pay from a wallet, and pays in about 10 s. Cut the block wait and say so on screen ("one block, about a minute, cut"). The answer arrives. |
| 1:30 | Prompt: "Deposit 60000 zats with overpay, then translate these three sentences into Kazakh one by one." | One deposit, one block, then each job answers in about 2 s. Show `credit_left_zats` falling. With auto top-up the credit refills in the background. |
| 2:10 | Terminal on xixi: `dashboard.py` for `provider-c` and for `agent-watch` | The provider sees only its own income, and its sales next to Overpay's real cost per job. The owner's watch-only wallet sees everything the agent paid, and cannot spend. |
| 2:40 | README section 3 table | On chain: no sender, receiver, amount or memo. Verification runs in the provider's own wallet, no third party. Close with the repo link. |

Commands for the dashboard step (on xixi):

```bash
cd ~/zbuild/zatrun
WALLET=~/zbuild/wallets/provider-c DEVTOOL=~/zbuild/zcash-devtool/target/release/zcash-devtool python3 dashboard.py
WALLET=~/zbuild/wallets/agent-watch DEVTOOL=~/zbuild/zcash-devtool/target/release/zcash-devtool python3 dashboard.py
```

Keep the video under 15 MB (for example 720p, `ffmpeg -i in.mp4 -vf scale=-2:720 -c:v libx264 -crf 30 -preset slow -c:a aac -b:a 64k out.mp4`).
