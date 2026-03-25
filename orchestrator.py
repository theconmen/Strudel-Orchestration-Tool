"""
Strudel Orchestrator - Core Engine
Manages pattern files, setlists, and timed playback scheduling.
"""

import json
import time
import threading
from pathlib import Path
from dataclasses import dataclass, field, asdict
from typing import Optional, Callable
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
    cues: list[PatternCue] = field(default_factory=list)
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

def list_patterns() -> list[Path]:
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

def list_setlists() -> list[Path]:
    return sorted(SETLISTS_DIR.glob("*.json"))


# ---------------------------------------------------------------------------
# Playback engine
# ---------------------------------------------------------------------------

class PlaybackEngine:
    """
    Schedules and fires pattern cues from a Setlist.
    Calls on_play(pattern_name, code) and on_stop() callbacks,
    which the browser bridge or any other backend can hook into.
    """

    def __init__(
        self,
        on_play: Callable[[str, str], None],
        on_stop: Callable[[], None],
        on_status: Optional[Callable[[str], None]] = None,
    ):
        self.on_play = on_play
        self.on_stop = on_stop
        self.on_status = on_status or (lambda msg: None)

        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._active_setlist: Optional[Setlist] = None
        self._start_time: Optional[float] = None
        self._current_cue: Optional[PatternCue] = None
        self.is_running = False
        self.is_paused = False

    # ---- public API -------------------------------------------------------

    def play_pattern_now(self, name: str):
        """Immediately play a single pattern (outside of any setlist)."""
        self._cancel_thread()
        code = read_pattern(name)
        self.on_play(name, code)
        self.on_status(f"▶  Playing: {name}")
        self.is_running = True

    def stop(self):
        """Stop everything."""
        self._cancel_thread()
        self.on_stop()
        self.is_running = False
        self._current_cue = None
        self.on_status("■  Stopped")

    def run_setlist(self, setlist: Setlist):
        """Start running a setlist in a background thread."""
        self._cancel_thread()
        self._active_setlist = setlist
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

    def elapsed(self) -> float:
        if self._start_time is None:
            return 0.0
        return time.time() - self._start_time

    def current_cue(self) -> Optional[PatternCue]:
        return self._current_cue

    # ---- internals --------------------------------------------------------

    def _setlist_loop(self, setlist: Setlist):
        while not self._stop_event.is_set():
            self._start_time = time.time()
            sorted_cues = sorted(setlist.cues, key=lambda c: c.start_offset)

            for cue in sorted_cues:
                if self._stop_event.is_set():
                    break

                # Wait until this cue's start time
                wait = cue.start_offset - self.elapsed()
                if wait > 0:
                    self.on_status(
                        f"⏳ Next: {cue.pattern_name} in {wait:.1f}s"
                    )
                    if self._stop_event.wait(timeout=wait):
                        break  # was stopped during wait

                if self._stop_event.is_set():
                    break

                # Fire the cue
                try:
                    code = read_pattern(cue.pattern_name)
                except FileNotFoundError:
                    log.warning(f"Pattern '{cue.pattern_name}' missing — skipping")
                    continue

                self._current_cue = cue
                label = cue.label or cue.pattern_name
                self.on_play(cue.pattern_name, code)
                self.on_status(
                    f"▶  [{label}]  duration={cue.duration}s  "
                    f"offset={cue.start_offset}s"
                )
                log.info(f"CUE: {cue.pattern_name} @ {cue.start_offset}s for {cue.duration}s")

                # If a duration is set, schedule a stop after it
                if cue.duration > 0:
                    if self._stop_event.wait(timeout=cue.duration):
                        break  # stopped during playback

                    # Only auto-stop if this is the last cue OR next cue
                    # starts later than now (gap between cues)
                    cue_idx = sorted_cues.index(cue)
                    if cue_idx < len(sorted_cues) - 1:
                        next_cue = sorted_cues[cue_idx + 1]
                        gap = next_cue.start_offset - (cue.start_offset + cue.duration)
                        if gap > 0.1:
                            self.on_stop()
                            self.on_status(
                                f"⏸  Gap of {gap:.1f}s before next cue"
                            )
                    else:
                        # Last cue — stop after duration
                        self.on_stop()

            if not setlist.loop or self._stop_event.is_set():
                break
            else:
                self.on_status("🔁 Looping setlist...")
                time.sleep(0.1)

        self.is_running = False
        self._current_cue = None
        self.on_status("■  Setlist finished")
        log.info("Setlist runner exited")

    def _cancel_thread(self):
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2)
        self._stop_event.clear()
        self._thread = None
