# zatrun

Pay zats per run: a private compute market where AI agents buy model inference from GPU owners and pay each job in shielded ZEC (Zcash testnet).

Category: I. Payments, Finance & Commerce. Challenge: Overpay, Open for Business. Network: Zcash testnet only. Repo: https://github.com/i-oeng/zatrun. License: MIT (`LICENSE`).

## 1. Team

- **i-oeng**: agent side and product: provider node, market MCP tools, registry, README, demo.
- **LDR0101**: payments: wallets, payment verification, prepaid credit, dashboards.

## 2. Project Description

**Problem.** AI agents are starting to pay for compute themselves. On public chains (x402 on Base, for example) every payment shows who bought compute from whom, how much and when, so anyone can map an agent's usage and a provider's income. Card based APIs need accounts and identity instead. People already trade AI API keys for shielded ZEC by hand on the Zcash forum.

**Who it is for.** Anyone with a spare GPU who wants to sell inference, and anyone running an AI agent who wants to buy it without an account and without leaking what they buy.

**How it works.**

1. A provider runs `provider.py`: a small HTTP server in front of Ollama on its own GPU, or in front of Overpay's inference API, with its own Zcash wallet.
2. The agent (Claude, through the MCP tools in `market.py`) calls `list_providers` and gets every registered provider's models, price and address live. Or it skips that call and lets `request_job` choose (provider left empty): the cheapest online provider for the model, under an optional price cap (`max_price_zats`), preferring providers where it already holds credit.
3. `request_job` opens a job. The provider answers **HTTP 402 Payment Required** with an x402 style challenge: amount in zatoshis, its address, and a memo equal to the job id. The challenge also carries the same request as a `zcash:` payment link (ZIP-321), so a person can pay the job from their own wallet (Zingo PC opens these links) and give the txid to `fetch_result`.
4. `pay` checks that the address the provider asks for is the one pinned for it in the registry, then sends the amount in a shielded transaction with the job id as the encrypted memo.
5. `fetch_result` hands the provider the txid. The provider checks **its own wallet**: an output of that transaction paid to it, with memo = job id, value at or above the price, mined. Then it runs the model once and returns the output.
6. **Prepaid credit (skips the block wait).** `deposit` sends one shielded payment with memo `credit-<account key>`, where the agent makes a random key for each provider. Once it confirms, the provider credits it, and every later `request_job` carries the key and runs at once, with no payment or wait per job. With `AUTO_TOPUP_ZATS` set, the agent tops the credit up in the background when it falls below half that amount, and opens an account the first time a provider asks it to pay, so jobs after the first never wait for a block.
7. **Sales next to costs.** The provider logs every job it sells with what the model cost it. Its dashboard shows the testnet ZEC it earned next to the real Overpay credits it spent, read from each answer's own receipt.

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
- **Pinned recipients.** Each registry entry pins the address its provider must be paid at (`payTo`). On mainnet it can name a zcash.me profile instead (`zcashme`): the agent looks up its address, requires the owner to have verified it, and compares. If the provider's server ever asks for a different address, the agent refuses to pay.
- **Wallet-openable payment requests.** Every 402 challenge includes a ZIP-321 `zcash:` link (address, amount, memo), so the same job can be paid by a person from a wallet app, not only by the agent.
- **Prepaid credit bound by memo.** A deposit counts only for the account key in its encrypted memo, and each deposit txid is credited once. The provider keeps balances on disk (they are customers' money) and stores only a hash of each key.
- **Pool.** On testnet (NU8, active since Dec 11 2026) payments land in the Ironwood shielded pool.

What stays private, and who can see it:

| Data | Public chain | Provider | Registry | Agent owner (viewing key) |
|---|---|---|---|---|
| Who paid whom | hidden | sees it was paid, not by whom | nothing | yes |
| Amount | hidden | its own income | nothing | yes |
| Memo (job id) | hidden | yes | nothing | yes |
| Job input and output | never on chain | yes (it runs the job) | nothing | no |

Not hidden: the agent's IP address from the provider (a mixnet or Tor transport is future work).

What Zcash guarantees, what our code enforces, and what depends on others:

- **Zcash:** the payment is shielded (sender, receiver, amount and memo are hidden on chain), the memo is readable only by the provider and the agent's viewing key, and the sender cannot take back a confirmed payment.
- **Our code, not Zcash:** one payment buys one job (the provider checks memo = job id and marks the job delivered); the agent's per-payment cap, paying only registered providers' addresses, and no double pay (`market.py` ledger). Anyone holding the agent's wallet keys outside these tools can still spend without limits.
- **Trust in the provider:** paying does not force delivery. There is no escrow (Zcash has none built in), so a provider could keep a payment and return nothing or a wrong output. Each job costs little, and the agent can stop using that provider.
- **Third parties:** the lightwalletd server (`testnet.zec.rocks`) sees each wallet's IP address and when it syncs, and, when a wallet downloads full transactions to read memos, which transactions it asked for. It never holds keys, balances or decrypted memos. The registry decides which providers the agent sees. A provider that runs on Overpay passes each job's input to Overpay and the model's company (for example DeepSeek or OpenAI), so they see the input and output too; Ollama providers keep jobs on their own machine. If a registry entry uses a zcash.me profile, zcash.me sees the agent's IP and which provider it is about to pay.

### Threat model

| Who | Can | Cannot, or how we limit it |
|---|---|---|
| Anyone watching the chain | See that shielded transactions happen, with their time and fee | See who paid whom, how much, or any memo |
| The lightwalletd server | See each wallet's IP, when it syncs, and which transactions it downloads | Spend, see balances or read memos. Running your own node removes it |
| A dishonest provider | Keep a payment or prepaid credit and deliver nothing, or return a wrong output; read the jobs it runs | Take more than one payment's worth at a time: the agent caps every payment and deposit (`MAX_PAY_ZATS`), so keep deposits small |
| Another agent | Learn a txid from the public chain | Reuse a payment (memo = job id, delivered once), claim someone's deposit (the memo binds it to an account key that only the provider can read), or spend someone's credit (the key is needed; the provider stores only its SHA-256 hash) |
| Someone between agent and provider | Read jobs, and the account key that each prepaid job carries | Nothing on xixi's Tailscale link (WireGuard encrypts it). On the open internet, put the provider behind HTTPS |
| Someone who copies the provider's `credits.json` | See balances | Spend them: it holds only key hashes |
| Someone in control of the agent's machine | Spend the agent's wallet directly; the caps only apply through our tools | Hide that money left: the watch-only wallet sees the balance drop. It sees recipient and memo for payments made through our tools; custom wallet software could leave those out |
| Someone who takes over a provider's server | Change the address it asks to be paid at | Get paid: the agent compares that address with the one pinned in the registry (or the provider's verified zcash.me address) and refuses on a mismatch |
| The registry | List a fake provider | Redirect a listed provider's payments: its address is pinned in the team's own `registry.json` |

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

It listens on port 8402 (`PORT`). Optional: `OLLAMA_URL` (default `http://127.0.0.1:11434`). Prepaid balances are saved next to the wallet, in `<WALLET>.credits.json` (`CREDITS`).

**Provider without a GPU, on Overpay** (resells Overpay's inference API for shielded ZEC): get an API token at https://overpay.com/account/api_keys (with merchant credits; set a spend limit), then start the provider with `OVERPAY_TOKEN` and Overpay model ids:

```bash
OVERPAY_TOKEN=<token> MODELS=deepseek/deepseek-chat PROVIDER_NAME=overpay-relay \
WALLET=... DEVTOOL=... PAY_TO=<provider address> PRICE_ZATS=10000 python3 provider.py
```

Each job places one Overpay order paid from credits (at most 25 cents held, the rest refunded) and returns its answer. Fastest models we measured (Dec 19): `meta-llama/llama-3.3-70b-instruct` 1.4 to 2 s, `deepseek/deepseek-chat` 1.3 to 2 s with spikes to 7 s (and the best Kazakh of the cheap models), `anthropic/claude-haiku-4.5` and `mistralai/mistral-large-2512` about 2 to 2.5 s. Each sale is appended to `<WALLET>.jobs.jsonl` (`JOBS`).

**Registry**: `registry.json` lists providers as `{"name", "url", "payTo"}`. Models and prices come live from each provider; `payTo` pins the address the agent will pay (or `"zcashme": "<username>"` on mainnet, see section 3). Our three demo providers run on xixi: `xixi` (Ollama, qwen3:8b, 10000 zats), `overpay` (deepseek-chat, 15000 zats) and `overpay-2` (deepseek-chat and llama-3.3-70b, 12000 zats).

**Agent**: `.mcp.json` registers the MCP server for Claude Code. Set `DEVTOOL` and `AGENT_WALLET` in it (`DEVTOOL` may be `ssh <host> <path to zcash-devtool>` when the wallet lives on another machine). Open Claude Code in this folder, approve the `zatrun` server and ask, for example: "Find the cheapest provider for qwen3:8b, pay for a job that translates this paragraph into Kazakh, and show me the result."

Tools: `list_providers`, `request_job`, `pay`, `fetch_result`, `deposit`. Example: "Deposit 50000 zats with xixi, then translate these three paragraphs into Kazakh." Or let it choose: "Translate this into Kazakh with deepseek/deepseek-chat on the cheapest provider, at most 13000 zats." `AUTO_TOPUP_ZATS` in `.mcp.json` (60000 in ours; 0 turns it off) keeps prepaid credit topped up in the background.

What each side is told: the agent gets every provider's models, price (zats and ZEC) and address; for each job either the output, the price drawn from credit and the credit left, or the full payment request (address, amount, memo, `zcash:` link, expiry). A job on credit is one call, since `request_job` can pick the provider itself. If the model fails, the agent gets the reason (for example Overpay's `upstream_unavailable`, so it can switch models) and its credit back, and the provider's log gets the same line with the job id and how long it ran.

**Dashboards** (`dashboard.py`, run where the wallet lives): the provider sees what it earned, from its own wallet; the agent's owner sees everything the agent paid, from a watch-only wallet made from the agent's viewing key (`zcash-devtool wallet -w <dir> init-fvk --fvk <UFVK>`). Each wallet decrypts only its own payments, so each side sees only its own data. Deposit keys are masked. A provider's dashboard also lists its sales: each job, how it was paid, the zats it earned and what Overpay charged for it, with totals kept apart (testnet ZEC earned, real Overpay credits spent). Totals come first, then payments and sales, newest first.

```bash
WALLET=<wallet dir> DEVTOOL=<zcash-devtool> python3 dashboard.py
watch -n 30 'WALLET=<wallet dir> DEVTOOL=<zcash-devtool> python3 dashboard.py'   # keep it on screen
```

## 6. Testing

Unit tests (no wallet or GPU needed):

```bash
python -m unittest test_provider test_market
```

Expected: `Ran 20 tests ... OK`. They cover the 402 flow, delivering each job once, retry after a model failure, the payment verifier against a wallet database (paid, underpaid, wrong memo, unmined, our own change), the pay tool's cap, input checks and no-double-pay ledger, prepaid credit (deposit credited once and only to its key, instant jobs, refund when the model fails, kept on disk as hashes), the dashboard report (masked deposit keys, change left out), the Overpay backend against canned API answers (delivered, payment failed, order failed, order refused with its reason, model error), the ZIP-321 link (amount and base64url memo decode back), choosing a provider (credit first, then price, within the cap), pinned addresses and the zcash.me check (mismatch and unverified refused), auto top-up (starts once, never waits on a payment in flight), and the sales log and its dashboard totals.

Local run without real money: start the provider with `FAKE_PAY=1` (accepts any txid starting with `fake`) and call `fetch_result` with txid `fake-test`.

Live on testnet (Dec 13 and Dec 18 2026):

- Go/no-go payment: 10000 zats with memo `job-gonogo-2abd6bb9`, tx `e84c035994c2645525d9cba65cd00e64c57bb5c8b34d9ca04917e96966d73f06`, mined at height 4,740,126; the provider saw the memo, and a watch-only wallet from the agent's viewing key saw it too.
- First paid job through the market tools: job `job-af0a6d7b93a2e6f9`, tx `63c8236ecd6f436be5c0cb724b575e37f67058dcccc01e021f3d195c3aabcd05`; the provider verified the payment 26 s after `pay` returned.
- Overpay backend, live (Dec 19 2026): `run_overpay` placed real orders on `deepseek/deepseek-chat`; the answer came back in about 2 s and each order was charged about $0.00002 in Overpay credits.
- Pay per job with a model answer, live (Dec 19 2026): job `job-e78a3bd0808c5b05` on the Overpay provider, 15000 zats, tx `5636a2cf132eedd5815bfe255f3a4d642cdd8ec3a92c4cb75bf4296c9478b8c3`. The agent's wallet synced and sent in 10 s; the answer came back 45 s after the payment was sent (one block).
- Pay per job on a GPU provider, live (Dec 19 2026): job `job-b6608a39e180eaac` on the Ollama provider `xixi` (qwen3:8b, thinking off), 10000 zats, tx `74be733a10845da6bb2cface769d85ed752dc8b7a042a4ece27e1ddd4079606e`. The wallet sent in 11 s; the answer came back 55 s after the payment. The GPU was shared with a training run, so the model ran mostly on the CPU at about 3 tokens a second.
- Prepaid credit, live (Dec 19 2026): a 60000 zat deposit to the Overpay provider (tx `ee31f7f04573851856c258ea8b82c2e4268448da2b04cfdee53053e49900f790`, mined at 4,761,856) was credited 33 s after `deposit` was called. The next two jobs answered in 3.1 s and 2.1 s with no payment of their own, and the credit went from 60000 to 30000 zats. The provider's dashboard lists the deposit; the owner's watch-only dashboard lists it with every other payment the agent made.

- Provider choice, pay per job (Dec 19 2026): asked for deepseek-chat at 13000 zats or less, the agent picked `overpay-2` (12000) over `overpay` (15000) and paid job `job-3a23a183e021c7dd`, tx `a36b3cb1a63d5a9ddbd4b9fa4bfe77844895afd386e8ba97fe280c56836bc944`. The wallet sent in 10.9 s; the answer came 19.8 s later.
- Auto top-up (Dec 19 2026): when the credit at `overpay` fell below 30000 zats, a 60000 zat deposit went out in the background and was credited 29 s after it was sent; the following jobs ran on credit in 3.6 s and 2.1 s. A 60000 zat deposit at `overpay-2` (tx `d38c9f82a284b2f7ee80443f947f236edb0fd014bb10ab43e7997affbdc35263`) was credited in 33 s.
- Sales dashboard (Dec 19 2026): the `overpay` provider showed 6 jobs sold for 0.0009 TAZ, for which Overpay charged $0.00011 in credits.

### How long each step takes (measured Dec 19 2026)

| Step | Time |
|---|---|
| Open a job (`request_job` to 402) | 0.3 s: one round trip over our Tailscale link, which goes through a relay; picking a provider adds about 0.4 s, then is reused for 30 s |
| Agent wallet sync | 1 to 5 s |
| Build, prove and send the payment | about 6 s |
| Wait for the block | 75 s on average, varies a lot (we saw 20 to 55 s) |
| Provider checks the payment (sync, fetch memos, query) | 3 to 6 s per check; the agent asks every 5 s |
| Model on Overpay (deepseek-chat, llama-3.3-70b) | 1.3 to 2 s, sometimes up to 7 s |
| Model on xixi's Ollama (qwen3:8b, GPU shared with training, mostly CPU) | about 6 s for a sentence |
| **A job paid per job, end to end** | about 30 to 90 s: payment 11 s, one block, the check, the model |
| **A job on prepaid credit, end to end** | **1.7 to 2.7 s**: the model plus one round trip |
| A deposit (once, or in the background with auto top-up) | about 30 to 90 s |

## 7. Project Limitations

- Testnet only.
- An Overpay provider earns testnet ZEC but Overpay credits are bought with mainnet ZEC, so it cannot yet pay its own inference bill from its earnings; that loop needs mainnet.
- Paying per job waits for one confirmation (one block, about 75 s on average) and cannot get faster than that. With prepaid credit only the deposit waits; jobs then take about 2 s, most of it the model. Overpay's answer time varies (deepseek-chat sometimes takes 4 to 7 s).
- Auto top-up spends from the agent's wallet without asking each time (each deposit still under `MAX_PAY_ZATS`). It is off unless `AUTO_TOPUP_ZATS` is set.
- zcash.me returns mainnet addresses, so on testnet we pin addresses in `registry.json`; the zcash.me check is tested against canned answers only.
- The ZIP-321 link is checked by our tests, not yet by paying it from a wallet app on testnet.
- Prepaid credit trusts the provider with the deposit until it is used up (no escrow, no withdrawal).
- Provider job state is in memory and is lost on restart; finished jobs are never pruned, so anyone can grow a provider's memory by opening unpaid jobs.
- A delivered result is not kept: if the agent loses the response, asking again returns 409 and the paid output is gone.
- A job on prepaid credit is charged the provider's current price; the agent's price cap is checked against `/info` cached for 30 s, so a price raised inside that window is charged in full. A prepaid request repeated after a timeout is charged again.
- If a payment reaches the network but its txid is not recorded (ssh drops, unexpected wallet output, ledger write fails), retrying sends a second payment, still under `MAX_PAY_ZATS`.
- Auto top-up gives up on a deposit after 240 s; if it confirms later, the next low balance sends a new deposit and the first one stays uncredited until `deposit` is called with its txid (it is in `payments.json`).
- The provider sees the agent's IP address.
- zcash-devtool is a developer tool, not a production wallet. We use it because it was the light wallet CLI that supported testnet NU8 when it activated.
- The Zcash testnet split on Dec 11 2026 (NU8). Some faucets and explorers stayed on a fork; `testnet.zec.rocks` and the Valar faucet follow the canonical chain.

## 8. Demo

Video (2:56): https://t.me/zcashkz/595/1672

Live on Zcash testnet, nothing mocked: Claude Code lists the providers, pays a GPU job in shielded ZEC and gets the answer, then the same payment on a public explorer and both dashboards. Scene list and timings: `DEMO.md`.

The paid job in the video: `job-5d5de1ae818238e8`, 10000 zats, block 4,765,495, txid [`18d1d3da8909eaead80be56d39e49601618733f29643c5dc274bad01a1ee99c4`](https://testnet.zecblock.com/tx/18d1d3da8909eaead80be56d39e49601618733f29643c5dc274bad01a1ee99c4).

## 9. Before the event, reuse and AI

- **Built before the event (Dec 12 to 18 2026):** provider node, market MCP tools, verifier, pay tool, tests, setup script.
- **Built during Build Weekend (Dec 19 to 20 2026):** prepaid credit and auto top-up, the Overpay backend, dashboards and sales log, the threat model, ZIP-321 payment links, provider choice under a price cap, pinned recipient addresses and the zcash.me check.
- **Reused:** zcash-devtool (MIT or Apache-2.0) as the wallet, run as a separate program; the MCP Python SDK (MIT); Ollama (MIT); Overpay's inference API, called over HTTP (no SDK); the x402 v2 challenge format (we follow its shape, no code reused).
- **License:** zatrun is MIT (`LICENSE`).
- **AI:** most of the code, the tests and this README were written with Claude (Claude Code) under the team's direction; the team reviewed, ran and tested it on testnet.
