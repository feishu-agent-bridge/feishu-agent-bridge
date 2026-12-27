#!/usr/bin/env bash
# 无 systemd 环境的监督脚本：崩溃自动拉起
cd "$(dirname "$0")"
set -a; . ./.env; set +a
while true; do
  ./venv/bin/python feishu_bridge.py >> bridge.log 2>&1 || python3 feishu_bridge.py >> bridge.log 2>&1
  echo "[supervisor] bridge exited, restarting in 5s $(date -u +%FT%T+00:00)" >> bridge.log
  sleep 5
done
