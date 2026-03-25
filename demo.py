"""
demo.py — Run this to see the orchestrator in action WITHOUT a browser.
It creates a sample setlist and runs it with the MockBridge.

Usage:  python demo.py
"""

import time
from orchestrator import PlaybackEngine, Setlist, PatternCue, save_pattern

# ── Create demo patterns if they don't exist ───────────────────────────────
save_pattern("beat1", 'sound("bd sd bd sd").bank("RolandTR808")')
save_pattern("bassline", 'note("c2 eb2 g2 bb2").sound("sawtooth").slow(2)')
save_pattern("melody", 'note("<c4 eb4 g4> <bb3 d4>").sound("piano").slow(4)')

# ── Build a setlist programmatically ──────────────────────────────────────
demo_set = Setlist(
    name="demo_set",
    loop=False,
    cues=[
        PatternCue(pattern_name="beat1",    start_offset=0,   duration=8,  label="Intro beat"),
        PatternCue(pattern_name="bassline", start_offset=8,   duration=8,  label="Bass enters"),
        PatternCue(pattern_name="melody",   start_offset=16,  duration=12, label="Full arrangement"),
        PatternCue(pattern_name="beat1",    start_offset=30,  duration=4,  label="Outro"),
    ],
)
demo_set.save()

print(f"\n{'─'*50}")
print(f"  DEMO SETLIST: {demo_set.name}")
print(f"  Total duration: {demo_set.total_duration()}s")
print(f"{'─'*50}\n")
for c in demo_set.cues:
    print(f"  [{c.start_offset:>5.1f}s]  {c.pattern_name:<12}  ▶ {c.duration}s   {c.label}")
print(f"\n{'─'*50}\n")

# ── Wire up mock bridge ────────────────────────────────────────────────────
from browser_bridge import MockBridge
bridge = MockBridge()
bridge.connect()

def on_play(name, code):
    bridge.load_and_play(code)

def on_stop():
    bridge.stop()

def on_status(msg):
    print(f"\n  STATUS: {msg}")

engine = PlaybackEngine(on_play=on_play, on_stop=on_stop, on_status=on_status)

print("Starting setlist...\n")
engine.run_setlist(demo_set)

# Wait for it to finish (total duration + small buffer)
time.sleep(demo_set.total_duration() + 2)
bridge.close()
print("\nDemo complete.")
