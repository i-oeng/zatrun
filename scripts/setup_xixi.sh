#!/usr/bin/env bash
# One-time setup on xixi: build zingo-cli (testnet wallet). Run as xixi: bash ~/zbuild/scripts/setup_xixi.sh
set -euo pipefail

sudo apt install -y libsqlite3-dev protobuf-compiler

command -v cargo >/dev/null || curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal
. "$HOME/.cargo/env"
command -v makers >/dev/null || cargo install cargo-make --locked

mkdir -p ~/zbuild ~/.local/bin
[ -d ~/zbuild/zingolib ] || git clone --depth 1 https://github.com/zingolabs/zingolib.git ~/zbuild/zingolib
cd ~/zbuild/zingolib
makers run-cli --build-only

ln -sf ~/zbuild/zingolib/target/release/zingolib-cli ~/.local/bin/zingo-cli
~/.local/bin/zingo-cli --help | head -5
echo "zingo-cli ready. Next: Day 1 wallet steps in PLAN.md"
