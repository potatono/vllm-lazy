#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

echo "==> Creating virtual environment at .venv"
python3 -m venv .venv

echo "==> Installing Python dependencies"
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

echo "==> Checking for vLLM"
if ! .venv/bin/python -c "import vllm" 2>/dev/null; then
    echo ""
    echo "WARNING: vLLM not found in .venv. Install it manually:"
    echo "  .venv/bin/pip install vllm"
    echo ""
    echo "For a specific CUDA version (e.g. CUDA 12.4):"
    echo "  .venv/bin/pip install vllm --extra-index-url https://download.pytorch.org/whl/cu124"
    echo ""
    echo "Verify GPU access inside WSL2 first:"
    echo "  nvidia-smi"
fi

echo "==> Creating logs directory"
mkdir -p "$SCRIPT_DIR/logs"

echo ""
echo "Setup complete."
echo ""
echo "Start the supervisor daemon:"
echo "  supervisord -c supervisord.conf"
echo ""
echo "Start/stop the service:"
echo "  supervisorctl -c supervisord.conf start vllm-service"
echo "  supervisorctl -c supervisord.conf stop vllm-service"
echo "  supervisorctl -c supervisord.conf status"
echo ""
echo "Interactive chat:"
echo "  .venv/bin/python -m cli.chat"
