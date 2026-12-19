#!/usr/bin/env bash
# One-time setup on Linux (Ubuntu): build zcash-devtool and create a testnet wallet.
# Usage: bash scripts/setup.sh [wallet-name]    (default: provider; use "agent" for the buyer)
set -euo pipefail
NAME=${1:-provider}
HOME_DIR=${ZATRUN_HOME:-$HOME/zatrun-data}
DEVTOOL_REV=8e760fe  # zcash-devtool main on Dec 11 2026: knows testnet NU8; tested

dpkg -s libsqlite3-dev protobuf-compiler >/dev/null 2>&1 || sudo apt install -y libsqlite3-dev protobuf-compiler
command -v cargo >/dev/null || { echo "install Rust first: https://rustup.rs"; exit 1; }

mkdir -p "$HOME_DIR/wallets" && chmod 700 "$HOME_DIR/wallets"
[ -d "$HOME_DIR/zcash-devtool" ] || git clone https://github.com/zcash/zcash-devtool.git "$HOME_DIR/zcash-devtool"
git -C "$HOME_DIR/zcash-devtool" checkout -q "$DEVTOOL_REV"
cargo build --release --manifest-path "$HOME_DIR/zcash-devtool/Cargo.toml"
D="$HOME_DIR/zcash-devtool/target/release/zcash-devtool"

W="$HOME_DIR/wallets/$NAME"
# empty stdin: generate a new seed, stored encrypted to the age key $W.age (never printed)
[ -d "$W" ] || (umask 077; printf '\n' | "$D" wallet -w "$W" init --name "$NAME" -i "$W.age" -n test)
"$D" wallet -w "$W" sync >/dev/null 2>&1
ADDR=$("$D" wallet -w "$W" list-addresses | grep -oE 'utest1[0-9a-z]+' | head -1)

cat <<DONE
Wallet $NAME ready. Address: $ADDR
  DEVTOOL=$D
  WALLET=$W
Fund it (agent): https://faucet.testnet.valargroup.dev/  (0.125 TAZ a day)
Run a provider:  WALLET=$W DEVTOOL=$D PAY_TO=$ADDR MODELS=<ollama models> python3 provider.py
DONE
