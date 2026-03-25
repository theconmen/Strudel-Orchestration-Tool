"""
Strudel Orchestrator - Core Engine
Manages pattern files, setlists, and timed playback scheduling.
"""

import json
import time
import threading
from pathlib import Path
from dataclasses import dataclass, field, asdict
from typing import Optional, Callable, List, Dict
from datetime import datetime
import logging

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

PATTERNS_DIR = Path("patterns")
SETLISTS_DIR = Path("setlists")

PATTERNS_DIR.mkdir(exist_ok=True)
SETLISTS_DIR.mkdir(exist_ok=True)


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------

@dataclass
class PatternCue:
    """A single cue in a setlist: which pattern, when, how long."""
    pattern_name: str          # filename without .strudel
    start_offset: float        # seconds from setlist start (0 = immediately)
    duration: float            # seconds to play before stopping (0 = play forever / until next cue)
    fade_in: float = 0.0       # seconds (reserved for future use)
    fade_out: float = 0.0      # seconds (reserved for future use)
    label: str = ""            # optional human label

    def to_dict(self):
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "PatternCue":
        return PatternCue(**d)


@dataclass
class Setlist:
    """An ordered collection of timed cues."""
    name: str
    cues: List[PatternCue] = field(default_factory=list)
    loop: bool = False         # restart setlist when finished

    def total_duration(self) -> float:
        if not self.cues:
            return 0.0
        last = max(self.cues, key=lambda c: c.start_offset + c.duration)
        return last.start_offset + last.duration

    def to_dict(self):
        return {
            "name": self.name,
            "loop": self.loop,
            "cues": [c.to_dict() for c in self.cues],
        }

    @staticmethod
    def from_dict(d: dict) -> "Setlist":
        cues = [PatternCue.from_dict(c) for c in d.get("cues", [])]
        return Setlist(name=d["name"], cues=cues, loop=d.get("loop", False))

    def save(self):
        path = SETLISTS_DIR / f"{self.name}.json"
        path.write_text(json.dumps(self.to_dict(), indent=2))
        log.info(f"Saved setlist → {path}")

    @staticmethod
    def load(name: str) -> "Setlist":
        path = SETLISTS_DIR / f"{name}.json"
        if not path.exists():
            raise FileNotFoundError(f"No setlist named '{name}'")
        return Setlist.from_dict(json.loads(path.read_text()))


# ---------------------------------------------------------------------------
# Pattern file management
# ---------------------------------------------------------------------------

def list_patterns() -> List[Path]:
    return sorted(PATTERNS_DIR.glob("*.strudel"))

def read_pattern(name: str) -> str:
    path = PATTERNS_DIR / f"{name}.strudel"
    if not path.exists():
        raise FileNotFoundError(f"Pattern '{name}' not found")
    return path.read_text()

def save_pattern(name: str, code: str) -> Path:
    path = PATTERNS_DIR / f"{name}.strudel"
    path.write_text(code)
    log.info(f"Saved pattern → {path}")
    return path

def delete_pattern(name: str):
    path = PATTERNS_DIR / f"{name}.strudel"
    path.unlink(missing_ok=True)

def list_setlists() -> List[Path]:
    return sorted(SETLISTS_DIR.glob("*.json"))


# ---------------------------------------------------------------------------
# Playback engine
# ---------------------------------------------------------------------------

class PlaybackEngine:
    """
    Schedules cues from a Setlist, maintaining a live set of active patterns.

    Instead of replacing the editor with one pattern at a time, the engine
    tracks which patterns are currently active and rebuilds a combined Strudel
    code block whenever that set changes — using Strudel's $: named pattern
    syntax so multiple patterns can run simultaneously.

    Example of what gets sent to the browser when two patterns are active:
        $: s("bd sd").bank("tr909")      // beat1
        $: note("c2 eb2").sound("bass")  // bassline

    When a cue ends, its named block is removed and the editor is updated,
    silencing just that pattern while others keep playing.
    """

    def __init__(
        self,
        on_update: Callable[[str], None],   # called with full combined code
        on_stop: Callable[[], None],         # called when everything stops
        on_status: Optional[Callable[[str], None]] = None,
    ):
        self.on_update = on_update
        self.on_stop = on_stop
        self.on_status = on_status or (lambda msg: None)

        self._thread: Optional[threading.Thread] = None
        self._watcher_threads: Optional[threading.Thread]
        self._stop_event = threading.Event()
        self._start_time: Optional[float] = None
        self.is_running = False

        # name → raw code string for every currently-playing pattern
        self._active_patterns: Dict[str, str] = {}
        self._lock = threading.Lock()   # protects _active_patterns

    # ---- public API -------------------------------------------------------

    def play_pattern_now(self, name: str):
        """Immediately play a single pattern, replacing everything active."""
        self._cancel_thread()
        with self._lock:
            self._active_patterns.clear()
            self._active_patterns[name] = read_pattern(name)
        self._push_update()
        self.on_status(f"▶  Playing: {name}")
        self.is_running = True

    def stop(self):
        """Stop everything and clear the editor."""
        self._cancel_thread()
        with self._lock:
            self._active_patterns.clear()
        self.on_stop()
        self.is_running = False
        self.on_status("■  Stopped")

    def run_setlist(self, setlist: Setlist):
        """Start running a setlist in a background thread."""
        self._cancel_thread()
        with self._lock:
            self._active_patterns.clear()
        self._stop_event.clear()
        self.is_running = True
        self._thread = threading.Thread(
            target=self._setlist_loop,
            args=(setlist,),
            daemon=True,
            name="setlist-runner",
        )
        self._thread.start()
        self.on_status(f"▶▶ Running setlist: {setlist.name}")

    def active_pattern_names(self) -> List[str]:
        with self._lock:
            return list(self._active_patterns.keys())

    def elapsed(self) -> float:
        if self._start_time is None:
            return 0.0
        return time.time() - self._start_time

    # ---- internals --------------------------------------------------------

    def _build_combined_code(self) -> str:
        """
        Combine all active patterns into one Strudel code block.

        Each pattern's code is wrapped in a $: named block so Strudel runs
        them all simultaneously. The pattern name becomes the $: identifier.

        If a pattern file already starts with $: (the user named it themselves)
        we use it as-is. Otherwise we wrap it automatically.
        """
        blocks = []
        with self._lock:
            for name, code in self._active_patterns.items():
                stripped = code.strip()
                if stripped.startswith("$:"):
                    # Already has named pattern syntax — use as-is
                    blocks.append(stripped)
                else:
                    # Wrap every line group as a named pattern
                    blocks.append(f"$: {stripped}")
        return "\n\n".join(blocks)

    def _push_update(self):
        """Rebuild combined code and send it to the browser."""
        combined = self._build_combined_code()
        if combined.strip():
            self.on_update(combined)
        else:
            self.on_stop()

    def _add_pattern(self, name: str):
        """Add a pattern to the active set and update the browser."""
        try:
            code = read_pattern(name)
        except FileNotFoundError:
            log.warning(f"Pattern '{name}' not found — skipping")
            return
        with self._lock:
            self._active_patterns[name] = code
        self._push_update()
        log.info(f"+ added pattern: {name}  (active: {list(self._active_patterns)})")

    def _remove_pattern(self, name: str):
        """Remove a pattern from the active set and update the browser."""
        with self._lock:
            self._active_patterns.pop(name, None)
        self._push_update()
        log.info(f"- removed pattern: {name}  (active: {list(self._active_patterns)})")

    def _setlist_loop(self, setlist: Setlist):
        """
        Background thread: walk through all cues sorted by start time.
        Each cue spawns its own mini-thread that waits for the cue's duration
        then removes the pattern — so multiple cues can overlap freely.
        """
        self._start_time = time.time()

        sorted_cues = sorted(setlist.cues, key=lambda c: c.start_offset)

        # Spawn a watcher thread per cue
        self._watcher_threads = []
        for cue in sorted_cues:
            if self._stop_event.is_set():
                break
            t = threading.Thread(
                target=self._run_cue,
                args=(cue,),
                daemon=True,
                name=f"cue-{cue.pattern_name}",
            )
            t.start()
            self._watcher_threads.append(t)

        # Wait for all cue watchers to finish (or stop signal)
        for t in self._watcher_threads:
            while t.is_alive():
                if self._stop_event.wait(timeout=0.1):
                    break

        if not self._stop_event.is_set():
            if setlist.loop:
                self.on_status("🔁 Looping setlist...")
                time.sleep(0.1)
                self._setlist_loop(setlist)   # recurse to loop
                return

        self.is_running = False
        with self._lock:
            self._active_patterns.clear()
        self.on_stop()
        self.on_status("■  Setlist finished")
        log.info("Setlist runner exited")

    def _run_cue(self, cue: PatternCue):
        """
        Thread for a single cue:
          1. Sleep until start_offset
          2. Add the pattern (browser updates immediately)
          3. Sleep for duration
          4. Remove the pattern (browser updates, others keep playing)
        """
        # Wait until this cue's scheduled start time
        wait = cue.start_offset - self.elapsed()
        if wait > 0:
            label = cue.label or cue.pattern_name
            self.on_status(f"⏳ [{label}] starts in {wait:.1f}s")
            if self._stop_event.wait(timeout=wait):
                return  # stopped before cue even started

        if self._stop_event.is_set():
            return

        # Start the pattern
        label = cue.label or cue.pattern_name
        self._add_pattern(cue.pattern_name)
        self.on_status(
            f"▶  [{label}]  duration={cue.duration}s  offset={cue.start_offset}s"
        )

        # Wait for its duration then remove it (0 = play forever)
        if cue.duration > 0:
            if not self._stop_event.wait(timeout=cue.duration):
                self._remove_pattern(cue.pattern_name)
                self.on_status(f"⏹  [{label}] ended")

    def _cancel_thread(self):
        for threads in self._watcher_threads:
            self._stop_event.set()
            if self._thread and self._thread.is_alive():
                self._thread.join(timeout=2)
            self._stop_event.clear()
            self._thread = None