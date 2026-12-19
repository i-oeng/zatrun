# zatrun

Pay zats per run: a private compute market where AI agents buy model inference from GPU owners and pay each job in shielded ZEC (Zcash testnet).

## 1. Team

- **i-oeng**: agent side and product: provider node, market MCP tools, registry, README, demo.
- **LDR0101**: payments: wallets, payment verification, prepaid credit, dashboards.

## 2. Project Description

**Problem.** AI agents are starting to pay for compute themselves. On public chains (x402 on Base, for example) every payment shows who bought compute from whom, how much and when, so anyone can map an agent's usage and a provider's income. Card based APIs need accounts and identity instead. People already trade AI API keys for shielded ZEC by hand on the Zcash forum.

**Who it is for.** Anyone with a spare GPU who wants to sell inference, and anyone running an AI agent who wants to buy it without an account and without leaking what they buy.

**How it works.**

1. A provider runs `provider.py`: a small HTTP server in front of Ollama, with its own Zcash wallet.
2. The agent (Claude, through the MCP tools in `market.py`) calls `list_providers` and gets every registered provider's models, price and address live.
3. `request_job` opens a job. The provider answers **HTTP 402 Payment Required** with an x402 style challenge: amount in zatoshis, its address, and a memo equal to the job id.
4. `pay` sends the amount to the provider in a shielded transaction with the job id as the encrypted memo.
5. `fetch_result` hands the provider the txid. The provider checks **its own wallet**: an output of that transaction paid to it, with memo = job id, value at or above the price, mined. Then it runs the model once and returns the output.

```
agent (Claude + market.py MCP tools)              provider (provider.py + Ollama + own wallet)
  list_providers  ---------- GET /info --------->  models, price, address
  request_job     ---------- POST /jobs -------->  402 {job_id, payTo, amount, memo=job_id}
  pay             ==== shielded ZEC, memo=job_id ====> (Zcash testnet)
  fetch_result    ---- POST /jobs/<id>/result ---->  sync own wallet, find the note, run the model
                  <--------- 200 {output} --------
```

## 3. Zcash Integration

- **Shielded payments with memos as job receipts.** Every job is paid by its own shielded transaction; the memo binds the payment to exactly one job, so a payment cannot be reused for another job and a job is delivered once.
- **Self-hosted verification, no facilitator.** The provider verifies payments in its own light wallet (zcash-devtool, built on librustzcash's `zcash_client_backend` and `zcash_client_sqlite`), synced from a public lightwalletd (`testnet.zec.rocks`). It reads the wallet's received outputs read-only. Nobody else holds the provider's keys or sees its earnings. (CipherPay's x402 needs the merchant to hand its viewing key to their hosted service; we do not.)
- **Viewing keys for audit.** The owner of an agent can watch all its spending with a watch-only wallet made from the agent's unified full viewing key (`init-fvk`), without being able to spend. Tested on testnet: the watch-only wallet sees the payment and its memo.
- **Agent wallet with guard rails.** `pay` only pays a registered provider's own address, has a per-payment cap (`MAX_PAY_ZATS`, default 0.001 ZEC), and keeps a ledger so retrying a job never pays twice.
- **Pool.** On testnet (NU8, active since Dec 11 2026) payments land in the Ironwood shielded pool.

What stays private, and who can see it:

| Data | Public chain | Provider | Registry | Agent owner (viewing key) |
|---|---|---|---|---|
| Who paid whom | hidden | sees it was paid, not by whom | nothing | yes |
| Amount | hidden | its own income | nothing | yes |
| Memo (job id) | hidden | yes | nothing | yes |
| Job input and output | never on chain | yes (it runs the job) | nothing | no |

Not hidden: the agent's IP address from the provider (a mixnet or Tor transport is future work).

## 4. Installation

Prerequisites: Linux (Ubuntu) for wallets and providers, Rust (https://rustup.rs) to build zcash-devtool, Python 3.10+, Ollama with at least one model on each provider. The agent side runs anywhere Python runs; its wallet can run on another machine over ssh.

```bash
git clone https://github.com/i-oeng/zatrun && cd zatrun
bash scripts/setup.sh provider   # builds zcash-devtool (pinned), creates a testnet wallet, prints its address
bash scripts/setup.sh agent      # same for the buyer's wallet
pip install -r requirements.txt  # agent machine only (MCP SDK); provider.py is stdlib only
```

Fund the agent address from the Valar testnet faucet: https://faucet.testnet.valargroup.dev/ (0.125 TAZ a day, enough for hundreds of jobs). The funds are spendable after about 10 confirmations (about 10 minutes).

## 5. Running the Project

**Provider** (values come from the setup script's output):

```bash
WALLET=~/zatrun-data/wallets/provider DEVTOOL=~/zatrun-data/zcash-devtool/target/release/zcash-devtool \
PAY_TO=<provider address> MODELS=qwen3:8b PRICE_ZATS=10000 PROVIDER_NAME=xixi python3 provider.py
```

It listens on port 8402 (`PORT`). Optional: `OLLAMA_URL` (default `http://127.0.0.1:11434`).

**Registry**: `registry.json` lists providers as `{"name", "url"}`. Models and prices come live from each provider.

**Agent**: `.mcp.json` registers the MCP server for Claude Code. Set `DEVTOOL` and `AGENT_WALLET` in it (`DEVTOOL` may be `ssh <host> <path to zcash-devtool>` when the wallet lives on another machine). Open Claude Code in this folder, approve the `zatrun` server and ask, for example: "Find the cheapest provider for qwen3:8b, pay for a job that translates this paragraph into Kazakh, and show me the result."

Tools: `list_providers`, `request_job`, `pay`, `fetch_result`.

## 6. Testing

Unit tests (no wallet or GPU needed):

```bash
python -m unittest test_provider test_market
```

Expected: `Ran 10 tests ... OK`. They cover the 402 flow, delivering each job once, retry after a model failure, the payment verifier against a wallet database (paid, underpaid, wrong memo, unmined, our own change), and the pay tool's cap, input checks and no-double-pay ledger.

Local run without real money: start the provider with `FAKE_PAY=1` (accepts any txid starting with `fake`) and call `fetch_result` with txid `fake-test`.

Live on testnet (Dec 13 and Dec 18 2026):

- Go/no-go payment: 10000 zats with memo `job-gonogo-2abd6bb9`, tx `e84c035994c2645525d9cba65cd00e64c57bb5c8b34d9ca04917e96966d73f06`, mined at height 4,740,126; the provider saw the memo, and a watch-only wallet from the agent's viewing key saw it too.
- First paid job through the market tools: job `job-af0a6d7b93a2e6f9`, tx `63c8236ecd6f436be5c0cb724b575e37f67058dcccc01e021f3d195c3aabcd05`; the provider verified the payment 26 s after `pay` returned.

## 7. Project Limitations

- Testnet only.
- Each job waits for one confirmation (one block, about 75 s on average). Prepaid credit to skip the wait is planned.
- Provider job state is in memory and is lost on restart.
- The provider sees the agent's IP address.
- zcash-devtool is a developer tool, not a production wallet. We use it because it was the light wallet CLI that supported testnet NU8 when it activated.
- The Zcash testnet split on Dec 11 2026 (NU8). Some faucets and explorers stayed on a fork; `testnet.zec.rocks` and the Valar faucet follow the canonical chain.

## 8. Demo

Video: to be added during Build Weekend.

## 9. Before the event, reuse and AI

- **Built before the event (Dec 12 to 18 2026):** everything in this repo so far: provider node, market MCP tools, verifier, pay tool, tests, setup script.
- **Reused:** zcash-devtool (MIT or Apache-2.0) as the wallet, run as a separate program; the MCP Python SDK (MIT); Ollama (MIT); the x402 v2 challenge format (we follow its shape, no code reused).
- **AI:** most of the code, the tests and this README were written with Claude (Claude Code) under the team's direction; the team reviewed, ran and tested it on testnet.
