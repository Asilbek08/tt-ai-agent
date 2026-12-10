#!/usr/bin/env bash
set -euo pipefail

SSH_HOST="${SSH_HOST:?SSH_HOST ni bering: SSH_HOST=server.example.com bash deploy/sync.sh}"
SSH_PORT="${SSH_PORT:-22}"
SSH_USER="${SSH_USER:-$USER}"
REMOTE_DIR="${REMOTE_DIR:-tt-ai-agent}"

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$APP_DIR"

EXCLUDES=(
  --exclude=.venv
  --exclude=sdk
  --exclude=data
  --exclude=__pycache__
  --exclude=.git
  --exclude=.env
  --exclude='*.pyc'
  --exclude='*.mo'
  --exclude='*.log'
  --exclude=.pytest_cache
)

echo "==> $SSH_USER@$SSH_HOST:$SSH_PORT -> ~/$REMOTE_DIR"
ssh -p "$SSH_PORT" "$SSH_USER@$SSH_HOST" "mkdir -p ~/$REMOTE_DIR"

tar czf - "${EXCLUDES[@]}" . \
  | ssh -p "$SSH_PORT" "$SSH_USER@$SSH_HOST" \
      "tar xzf - -C ~/$REMOTE_DIR && chmod +x ~/$REMOTE_DIR/deploy/*.sh"

echo
echo "Ko'chirildi. Endi serverda:"
echo "  ssh -p $SSH_PORT $SSH_USER@$SSH_HOST"
echo "  cd ~/$REMOTE_DIR && bash deploy/install.sh"
