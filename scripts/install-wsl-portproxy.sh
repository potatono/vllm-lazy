#!/bin/sh
# Runs setup-portproxy.ps1 via PowerShell elevated as Administrator.
# Must be run from WSL2. A UAC prompt will appear on the Windows desktop.

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PS1_WSL="${SCRIPT_DIR}/setup-portproxy.ps1"
PS1_WIN="$(wslpath -w "$PS1_WSL")"

powershell.exe -Command "Start-Process powershell -Verb RunAs -Wait -ArgumentList '-ExecutionPolicy Bypass -File \"${PS1_WIN}\"'"
