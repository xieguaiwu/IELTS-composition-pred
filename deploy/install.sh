#!/usr/bin/env bash
# IELTS-pred 部署脚本：/opt/ielts-pred + cron 安装
# 用法: bash deploy/install.sh
set -euo pipefail

APP_DIR="/opt/ielts-pred"
PY="/root/anaconda3/bin/python"

echo "==> 1. 依赖检查"
$PY -c "import click, pandas, sklearn, sentence_transformers" 2>/dev/null || {
  echo "缺少依赖，请先: pip install click pyyaml pandas numpy scikit-learn statsmodels beautifulsoup4 lxml httpx jinja2 matplotlib sentence-transformers pytrends"
  exit 1
}

echo "==> 2. 初始化数据库"
cd "$APP_DIR"
env PYTHONPATH=src $PY -m ielts.cli quality || true

echo "==> 3. 安装 cron（每周采集 + 每月报告）"
CRON_LINES=(
  "0 3 * * 0 cd $APP_DIR && env PYTHONPATH=src $PY -u -m ielts.cli collect >> /opt/ielts-pred/logs/collect.log 2>&1"
  "30 3 * * 0 cd $APP_DIR && env PYTHONPATH=src $PY -u -m ielts.cli signals pull >> /opt/ielts-pred/logs/signals.log 2>&1"
  "0 4 1 * * cd $APP_DIR && env PYTHONPATH=src $PY -u -m ielts.cli backtest --route r1 >> /opt/ielts-pred/logs/backtest.log 2>&1 && env PYTHONPATH=src $PY -u -m ielts.cli report --route r1 >> /opt/ielts-pred/logs/report.log 2>&1"
)
mkdir -p "$APP_DIR/logs"
crontab -l 2>/dev/null | grep -v 'ielts.cli' | crontab -
for line in "${CRON_LINES[@]}"; do
  (crontab -l 2>/dev/null; echo "$line") | crontab -
done
echo "==> cron 已安装:"
crontab -l | grep ielts

echo "==> 完成 ✅"
