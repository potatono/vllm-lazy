#!/usr/bin/env python3
"""Interactive chat CLI for the vLLM background service."""
from __future__ import annotations

import json
import sys
from typing import Iterator

import httpx
from rich.console import Console
from rich.live import Live
from rich.markdown import Markdown
from rich.panel import Panel
from rich.prompt import Prompt
from rich.table import Table

BASE_URL = "http://localhost:8556"
console = Console()


# ---------------------------------------------------------------------------
# API helpers
# ---------------------------------------------------------------------------

def fetch_models() -> list[str]:
    with httpx.Client(timeout=10.0) as client:
        resp = client.get(f"{BASE_URL}/v1/models")
        resp.raise_for_status()
        return [m["id"] for m in resp.json().get("data", [])]


def stream_chat(model: str, messages: list[dict]) -> Iterator[str]:
    """Yield text deltas from a streaming chat completion."""
    with httpx.Client(timeout=httpx.Timeout(None)) as client:
        with client.stream(
            "POST",
            f"{BASE_URL}/v1/chat/completions",
            json={"model": model, "messages": messages, "stream": True},
            headers={"Accept": "text/event-stream"},
        ) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines():
                if not line.startswith("data: "):
                    continue
                data = line[6:]
                if data.strip() == "[DONE]":
                    break
                try:
                    delta = json.loads(data)["choices"][0]["delta"].get("content", "")
                    if delta:
                        yield delta
                except (KeyError, json.JSONDecodeError):
                    continue


# ---------------------------------------------------------------------------
# UI helpers
# ---------------------------------------------------------------------------

def select_model(models: list[str]) -> str:
    table = Table(title="Available Models", show_lines=True)
    table.add_column("#", style="cyan", justify="right")
    table.add_column("Model", style="green")
    for i, name in enumerate(models):
        table.add_row(str(i + 1), name)
    console.print(table)

    while True:
        choice = Prompt.ask("Select model (number or name)", default=models[0])
        if choice in models:
            return choice
        try:
            idx = int(choice) - 1
            if 0 <= idx < len(models):
                return models[idx]
        except ValueError:
            pass
        console.print("[red]Invalid selection. Try again.[/red]")


def print_welcome(model: str) -> None:
    console.print(Panel(
        f"[bold green]Model:[/bold green] {model}\n"
        "[dim]Commands:  /clear   /model   /quit[/dim]",
        title="vLLM Chat",
        expand=False,
    ))


# ---------------------------------------------------------------------------
# Chat loop
# ---------------------------------------------------------------------------

def chat_loop(model: str) -> str | None:
    """
    Run the interactive chat loop.
    Returns "switch" if the user typed /model, else None when done.
    """
    print_welcome(model)
    history: list[dict] = []

    while True:
        try:
            user_input = Prompt.ask("[bold blue]You[/bold blue]")
        except (KeyboardInterrupt, EOFError):
            console.print("\n[dim]Interrupted.[/dim]")
            return None

        cmd = user_input.strip().lower()
        if cmd == "/quit":
            console.print("[dim]Goodbye.[/dim]")
            return None
        if cmd == "/clear":
            history.clear()
            console.print("[dim]Conversation cleared.[/dim]")
            continue
        if cmd == "/model":
            return "switch"
        if not user_input.strip():
            continue

        history.append({"role": "user", "content": user_input})

        console.print("[bold magenta]Assistant[/bold magenta]")
        full_response = ""
        try:
            with Live(console=console, refresh_per_second=15) as live:
                for delta in stream_chat(model, history):
                    full_response += delta
                    live.update(Markdown(full_response))
        except httpx.HTTPStatusError as e:
            console.print(f"[red]HTTP {e.response.status_code}: {e.response.text}[/red]")
            history.pop()
            continue
        except httpx.RequestError as e:
            console.print(f"[red]Request error: {e}[/red]")
            history.pop()
            continue

        console.print()
        if full_response:
            history.append({"role": "assistant", "content": full_response})


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    console.print(f"[bold]vLLM Chat[/bold] — connecting to [cyan]{BASE_URL}[/cyan]")

    try:
        models = fetch_models()
    except httpx.ConnectError:
        console.print(f"[red]Cannot connect to {BASE_URL}[/red]")
        console.print("Start the service with:")
        console.print("  supervisorctl -c supervisord.conf start vllm-service")
        sys.exit(1)
    except httpx.HTTPStatusError as e:
        console.print(f"[red]Service error: {e}[/red]")
        sys.exit(1)

    if not models:
        console.print("[red]No models configured. Check config.yaml.[/red]")
        sys.exit(1)

    model = select_model(models)
    while True:
        result = chat_loop(model)
        if result is None:
            break
        if result == "switch":
            model = select_model(models)


if __name__ == "__main__":
    main()
