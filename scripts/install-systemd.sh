#!/bin/sh
# Installs a systemd user service that starts supervisord for vllm-lazy.
# Run as the user who will own the service (not root).

set -e

PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SERVICE_NAME="vllm-lazy"
SERVICE_FILE="$HOME/.config/systemd/user/${SERVICE_NAME}.service"

# Check if systemd is running
if ! systemctl --user is-system-running > /dev/null 2>&1 && ! systemctl --user status > /dev/null 2>&1; then
    echo "ERROR: systemd is not running in this WSL2 instance."
    echo ""
    echo "Enable it by adding the following to /etc/wsl.conf (requires sudo):"
    echo ""
    echo "  [boot]"
    echo "  systemd=true"
    echo ""
    echo "Then run: wsl --shutdown   (from PowerShell/CMD)"
    echo "And reopen your WSL terminal. Then re-run this script."
    exit 1
fi

mkdir -p "$HOME/.config/systemd/user"

cat > "$SERVICE_FILE" <<EOF
[Unit]
Description=vllm-lazy supervisor daemon
After=network.target

[Service]
Type=forking
WorkingDirectory=${PROJECT_ROOT}
ExecStart=/usr/bin/supervisord -c ${PROJECT_ROOT}/conf/supervisor/supervisord.conf
ExecStop=/usr/bin/supervisorctl -c ${PROJECT_ROOT}/conf/supervisor/supervisord.conf shutdown
PIDFile=${PROJECT_ROOT}/log/supervisord.pid
Restart=on-failure

[Install]
WantedBy=default.target
EOF

echo "Wrote $SERVICE_FILE"

systemctl --user daemon-reload
systemctl --user enable "$SERVICE_NAME"

echo ""
echo "Service installed. To start it now:"
echo "  systemctl --user start $SERVICE_NAME"
echo ""
echo "To start automatically when WSL boots:"
echo "  loginctl enable-linger \$USER"
