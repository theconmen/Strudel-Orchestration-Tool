# 🎵 Strudel Orchestrator

A Python tool to manage, schedule, and perform with multiple Strudel pattern files.

## What it does

- **Pattern library** — store `.strudel` files in the `patterns/` folder
- **Setlists** — define which patterns play, when they start, and for how long
- **Playback engine** — runs a background thread that fires cues at the right time
- **Browser bridge** — controls the Strudel REPL via Playwright (Chromium automation)
- **TUI** — interactive terminal UI powered by `rich`

---

## Setup

### 1. Install Python dependencies

```bash
pip install -r requirements.txt
playwright install chromium
```

### 2. Run Strudel locally

```bash
# Clone and run Strudel (requires Node.js + pnpm)
git clone https://codeberg.org/uzu/strudel
cd strudel
corepack enable && corepack prepare pnpm@latest
pnpm install && pnpm build
pnpm preview          # → http://localhost:4321
```

Alternatively, install [Strudel as a PWA](https://strudel.cc/learn/pwa/) from strudel.cc in Chrome,
then point the orchestrator at `https://strudel.cc`.

### 3. Launch the orchestrator

```bash
# In the strudel_orchestrator/ folder:
python main.py                          # connects to http://localhost:4321
python main.py --url https://strudel.cc # use the live site instead
python main.py --mock                   # no browser, prints actions to console
```

---

## Files

```
strudel_orchestrator/
├── main.py            # TUI entry point
├── orchestrator.py    # PlaybackEngine, Setlist, PatternCue, file management
├── browser_bridge.py  # StrudelBridge (Playwright) + MockBridge
├── demo.py            # Run a demo setlist without a browser
├── requirements.txt
├── patterns/          # your .strudel files go here
│   ├── beat1.strudel
│   ├── bassline.strudel
│   └── melody.strudel
└── setlists/          # auto-saved JSON setlists
    └── demo_set.json
```

---

## TUI Commands

| Key | Action |
|-----|--------|
| `p` | Play a pattern immediately |
| `s` | Stop playback |
| `r` | Run a setlist |
| `n` | Write a new pattern |
| `c` | Create a new setlist |
| `e` | Edit an existing setlist |
| `d` | Delete a pattern or setlist |
| `q` | Quit |

---

## Setlist JSON format

Setlists are saved as plain JSON so you can edit them by hand:

```json
{
  "name": "my_set",
  "loop": false,
  "cues": [
    { "pattern_name": "beat1",    "start_offset": 0,  "duration": 16, "label": "Intro" },
    { "pattern_name": "bassline", "start_offset": 16, "duration": 16, "label": "Drop" },
    { "pattern_name": "melody",   "start_offset": 32, "duration": 32, "label": "Full" }
  ]
}
```

- `start_offset` — seconds from the moment the setlist starts
- `duration` — how long to play before the engine auto-stops (0 = play until next cue)
- Cues can **overlap** — the engine fires each cue at its offset independently

---

## Demo (no browser needed)

```bash
python demo.py
```

This builds a sample setlist and runs it through the MockBridge,
printing each action to the terminal so you can verify the timing logic.
