#!/bin/bash
# 合成した会話ログを、隔離環境の会話ログの置き場に作る
set -e
mkdir -p src
python3 -B "$(dirname "$0")/../make_logs.py" "$HOME/.claude" "$PWD"
