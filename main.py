"""
Strudel Orchestrator — Interactive TUI
Run with:  python main.py
           python main.py --mock        (no real browser, for testing)
           python main.py --url http://localhost:4321
"""

import sys
import time
import argparse
from pathlib import Path

from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.columns import Columns
from rich.prompt import Prompt, Confirm, IntPrompt, FloatPrompt
from rich.live import Live
from rich.text import Text
from rich import box
from rich.layout import Layout
from rich.align import Align

from orchestrator import (
    PlaybackEngine, Setlist, PatternCue,
    list_patterns, list_setlists, read_pattern, save_pattern, delete_pattern,
    PATTERNS_DIR, SETLISTS_DIR,
)

console = Console()

# ── Global status line updated by the engine ──────────────────────────────
_status_line = "Idle"

def set_status(msg: str):
    global _status_line
    _status_line = msg


# ── Display helpers ────────────────────────────────────────────────────────

def patterns_table() -> Table:
    t = Table(title="📁 Patterns", box=box.ROUNDED, border_style="cyan", expand=True)
    t.add_column("#", style="bold cyan", width=4)
    t.add_column("Name", style="bold white")
    t.add_column("Preview", style="dim")
    for i, p in enumerate(list_patterns(), 1):
        preview = p.read_text().strip().replace("\n", " ")[:55]
        t.add_row(str(i), p.stem, preview + ("…" if len(preview) == 55 else ""))
    return t


def setlists_table() -> Table:
    t = Table(title="🎬 Setlists", box=box.ROUNDED, border_style="magenta", expand=True)
    t.add_column("#", style="bold magenta", width=4)
    t.add_column("Name", style="bold white")
    t.add_column("Cues", justify="right")
    t.add_column("Duration", justify="right")
    t.add_column("Loop")
    for i, p in enumerate(list_setlists(), 1):
        sl = Setlist.load(p.stem)
        t.add_row(
            str(i),
            sl.name,
            str(len(sl.cues)),
            f"{sl.total_duration():.1f}s",
            "🔁" if sl.loop else "—",
        )
    return t


def cues_table(sl: Setlist) -> Table:
    t = Table(title=f'Cues in "{sl.name}"', box=box.SIMPLE_HEAD, border_style="yellow")
    t.add_column("#", width=4)
    t.add_column("Pattern", style="bold white")
    t.add_column("Start", justify="right", style="green")
    t.add_column("Duration", justify="right", style="yellow")
    t.add_column("Label", style="dim")
    for i, c in enumerate(sl.cues, 1):
        dur = f"{c.duration}s" if c.duration > 0 else "∞"
        t.add_row(str(i), c.pattern_name, f"{c.start_offset}s", dur, c.label)
    return t


def status_panel() -> Panel:
    return Panel(
        Align.center(Text(_status_line, style="bold green")),
        title="Status",
        border_style="green",
        height=3,
    )


def help_panel() -> Panel:
    lines = (
        "[bold cyan]p[/]  Play pattern   [bold cyan]s[/]  Stop\n"
        "[bold cyan]r[/]  Run setlist    [bold cyan]n[/]  New pattern\n"
        "[bold cyan]c[/]  Create setlist [bold cyan]e[/]  Edit setlist\n"
        "[bold cyan]d[/]  Delete…        [bold cyan]q[/]  Quit"
    )
    return Panel(lines, title="Commands", border_style="blue", expand=False)


# ── Command handlers ───────────────────────────────────────────────────────

def cmd_play_pattern(engine: PlaybackEngine):
    patterns = list_patterns()
    if not patterns:
        console.print("[red]No patterns found.[/]")
        return
    console.print(patterns_table())
    choice = IntPrompt.ask("Pattern #", default=1)
    if 1 <= choice <= len(patterns):
        engine.play_pattern_now(patterns[choice - 1].stem)
    else:
        console.print("[red]Invalid choice[/]")


def cmd_run_setlist(engine: PlaybackEngine):
    sets = list_setlists()
    if not sets:
        console.print("[red]No setlists found. Create one first.[/]")
        return
    console.print(setlists_table())
    choice = IntPrompt.ask("Setlist #", default=1)
    if 1 <= choice <= len(sets):
        sl = Setlist.load(sets[choice - 1].stem)
        console.print(cues_table(sl))
        engine.run_setlist(sl)
    else:
        console.print("[red]Invalid choice[/]")


def cmd_new_pattern():
    name = Prompt.ask("Pattern name (no spaces)")
    name = name.strip().replace(" ", "_")
    console.print("[dim]Enter Strudel code. Type [bold]END[/bold] on its own line to finish.[/dim]")
    lines = []
    while True:
        line = input()
        if line.strip().upper() == "END":
            break
        lines.append(line)
    code = "\n".join(lines)
    save_pattern(name, code)
    console.print(f"[green]✓ Saved patterns/{name}.strudel[/green]")


def cmd_create_setlist():
    """Walk the user through building a new setlist interactively."""
    patterns = list_patterns()
    if not patterns:
        console.print("[red]No patterns found. Add some first.[/]")
        return

    name = Prompt.ask("Setlist name")
    loop = Confirm.ask("Loop when finished?", default=False)
    sl = Setlist(name=name.strip().replace(" ", "_"), loop=loop)

    console.print("\n[bold]Add cues[/bold] — one per pattern. Enter [bold]done[/bold] when finished.\n")
    console.print(patterns_table())

    while True:
        raw = Prompt.ask("\nPattern # (or [bold]done[/bold])")
        if raw.strip().lower() == "done":
            break
        try:
            idx = int(raw)
            if not (1 <= idx <= len(patterns)):
                raise ValueError
        except ValueError:
            console.print("[red]Invalid number[/]")
            continue

        pattern_name = patterns[idx - 1].stem
        start = FloatPrompt.ask(f"  Start offset (seconds from setlist start)", default=0.0)
        duration = FloatPrompt.ask(f"  Duration (seconds to play, 0 = until next cue fires)", default=16.0)
        label = Prompt.ask(f"  Label (optional)", default="")

        sl.cues.append(PatternCue(
            pattern_name=pattern_name,
            start_offset=start,
            duration=duration,
            label=label,
        ))
        console.print(f"  [green]+ Added cue: {pattern_name} @ {start}s for {duration}s[/green]")

    if sl.cues:
        sl.save()
        console.print(f"\n[green]✓ Setlist '{sl.name}' saved with {len(sl.cues)} cues.[/green]")
        console.print(cues_table(sl))
    else:
        console.print("[yellow]No cues added — setlist not saved.[/yellow]")


def cmd_edit_setlist():
    sets = list_setlists()
    if not sets:
        console.print("[red]No setlists.[/]")
        return
    console.print(setlists_table())
    choice = IntPrompt.ask("Setlist # to edit", default=1)
    if not (1 <= choice <= len(sets)):
        return
    sl = Setlist.load(sets[choice - 1].stem)
    console.print(cues_table(sl))

    action = Prompt.ask("Action", choices=["add", "remove", "reorder", "cancel"], default="add")
    if action == "cancel":
        return

    elif action == "remove":
        idx = IntPrompt.ask("Remove cue #", default=1)
        if 1 <= idx <= len(sl.cues):
            removed = sl.cues.pop(idx - 1)
            console.print(f"[yellow]Removed cue: {removed.pattern_name}[/yellow]")
            sl.save()

    elif action == "add":
        patterns = list_patterns()
        console.print(patterns_table())
        pidx = IntPrompt.ask("Pattern #", default=1)
        if 1 <= pidx <= len(patterns):
            pattern_name = patterns[pidx - 1].stem
            start = FloatPrompt.ask("Start offset (s)", default=0.0)
            duration = FloatPrompt.ask("Duration (s)", default=16.0)
            label = Prompt.ask("Label (optional)", default="")
            sl.cues.append(PatternCue(pattern_name, start, duration, label=label))
            sl.save()
            console.print(f"[green]✓ Added {pattern_name}[/green]")

    elif action == "reorder":
        console.print("[dim]Enter cue numbers in the new order, space-separated:[/dim]")
        raw = input().strip().split()
        try:
            indices = [int(x) - 1 for x in raw]
            sl.cues = [sl.cues[i] for i in indices]
            sl.save()
            console.print("[green]✓ Reordered[/green]")
        except Exception as e:
            console.print(f"[red]Error: {e}[/red]")


def cmd_delete(engine: PlaybackEngine):
    what = Prompt.ask("Delete", choices=["pattern", "setlist", "cancel"], default="cancel")
    if what == "cancel":
        return
    if what == "pattern":
        patterns = list_patterns()
        console.print(patterns_table())
        idx = IntPrompt.ask("Pattern #")
        if 1 <= idx <= len(patterns):
            p = patterns[idx - 1]
            if Confirm.ask(f"Delete {p.name}?", default=False):
                delete_pattern(p.stem)
                console.print(f"[yellow]Deleted {p.name}[/yellow]")
    elif what == "setlist":
        sets = list_setlists()
        console.print(setlists_table())
        idx = IntPrompt.ask("Setlist #")
        if 1 <= idx <= len(sets):
            p = sets[idx - 1]
            if Confirm.ask(f"Delete {p.name}?", default=False):
                p.unlink()
                console.print(f"[yellow]Deleted {p.name}[/yellow]")


# ── Main loop ──────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Strudel Orchestrator")
    parser.add_argument("--url", default="http://localhost:3009", help="Strudel REPL URL")
    parser.add_argument("--mock", action="store_true", help="Use mock bridge (no browser)")
    args = parser.parse_args()

    # Choose bridge
    if args.mock:
        from browser_bridge import MockBridge
        bridge = MockBridge()
    else:
        from browser_bridge import StrudelBridge
        bridge = StrudelBridge(url=args.url)

    bridge.connect()

    # Wire engine callbacks
    def on_update(combined_code: str):
        bridge.load_and_play(combined_code)

    def on_stop():
        bridge.stop()

    engine = PlaybackEngine(on_update=on_update, on_stop=on_stop, on_status=set_status)

    console.print(Panel.fit(
        "[bold magenta]🎵  Strudel Orchestrator[/bold magenta]\n"
        f"[dim]REPL → {args.url}{'  (MOCK)' if args.mock else ''}[/dim]",
        border_style="magenta",
    ))

    try:
        while True:
            console.print()
            console.print(Columns([patterns_table(), setlists_table()]))
            console.print(status_panel())
            console.print(help_panel())

            # Drain any pending browser jobs (play/stop) queued by background thread
            bridge.pump()

            cmd = Prompt.ask("\n[bold]Command[/bold]").strip().lower()

            if cmd == "p":
                cmd_play_pattern(engine)
            elif cmd == "s":
                engine.stop()
            elif cmd == "r":
                cmd_run_setlist(engine)
            elif cmd == "n":
                cmd_new_pattern()
            elif cmd == "c":
                cmd_create_setlist()
            elif cmd == "e":
                cmd_edit_setlist()
            elif cmd == "d":
                cmd_delete(engine)
            elif cmd in ("q", "quit", "exit"):
                if Confirm.ask("Quit?", default=True):
                    break
            else:
                console.print("[dim]Unknown command. See help above.[/dim]")

    except KeyboardInterrupt:
        pass
    finally:
        engine.stop()
        bridge.close()
        console.print("\n[magenta]Goodbye 👋[/magenta]")


if __name__ == "__main__":
    main()