# Background vLLM on WSL2

This project configures vLLM to run in the background on a WSL2 instance.
Other services and agent frameworks on the local network will leverage this
service on one or more machines.

The project has the following goals:

1.  Spins up one or more LLMs on demand as configured.
2.  Multiple models may be loaded simultaneously if VRAM permits; each model
    has its own inactivity timer.
3.  Unloads LLMs after a configured period of inactivity (default 15 minutes).
    Unloading kills the vLLM process entirely to fully release VRAM.
4.  Allows the local machine to be used for gaming and streaming when not
    active.
5.  Minimizes the amount of memory and compute used when not active.
6.  Runs in a python virtual environment.
7.  Has a self contained supervisord configuration to start/stop; supervisor
    is assumed installed globally in the WSL2 instance. The service is started
    manually (not on WSL2 boot).
8.  Is accessible on all interfaces via port 8556 (VLLM on telephone pad).
    LAN access requires a Windows-side port proxy and firewall rule (see
    [Windows networking](#windows-networking) below).
9.  Has a local interactive chat tool for sending messages to the loaded model
    and receiving streamed responses.
10. Is well positioned to support OpenClaw instances on the local network.
11. Exposes an OpenAI-compatible REST API (`/v1/chat/completions`,
    `/v1/completions`, `/v1/models`) so existing clients require no changes.
12. Provides a `/health` endpoint that clients can poll to determine when a
    model has finished loading and is ready to serve requests.
13. No authentication is required; the service assumes a trusted LAN
    environment.

## Prerequisites

- NVIDIA GPU with drivers supporting WSL2 GPU passthrough
  (`nvidia-smi` must work inside WSL2)
- CUDA toolkit compatible with the installed vLLM version
- Python 3.10+
- `supervisord` installed globally in the WSL2 instance

## Model Configuration

Models are defined in `config.yaml`. Each entry specifies:

- `name` — display name / routing key
- `model` — HuggingFace model ID or absolute local path
- `quantization` — optional (`awq`, `gptq`, `bitsandbytes`, or omit for none)
- `dtype` — e.g. `auto`, `float16`, `bfloat16`
- `max_model_len` — context window length in tokens
- `tensor_parallel_size` — number of GPUs to shard across (default `1`)
- `inactivity_timeout` — seconds before auto-unload (default `900`)

Models are stored in the HuggingFace cache (`~/.cache/huggingface`) or at an
explicit local path defined in `config.yaml`. Ensure sufficient disk space before downloading.

## Windows Networking

WSL2 uses a NAT'd internal IP that changes on every Windows restart. To expose
port 8556 to the LAN:

1. Run `scripts/setup-portproxy.ps1` as Administrator on the Windows host.
   This creates a `netsh interface portproxy` rule forwarding LAN port 8556
   to the current WSL2 IP, and adds a Windows Firewall inbound rule.
2. Re-run the script after each Windows restart (the WSL2 IP will have changed).

## Logging

Logs are written to `logs/` within the project directory. Log level and
rotation policy are configurable in `config.yaml`.
