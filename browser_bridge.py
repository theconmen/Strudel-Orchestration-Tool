"""
Browser Bridge — controls the Strudel REPL running in a local browser tab.
Uses a thread-safe queue so Playwright always runs on the main thread,
avoiding the "Cannot switch to a different thread" greenlet error.
"""

import time
import queue
import logging

log = logging.getLogger(__name__)


class StrudelBridge:
    """
    Opens a Chromium window pointed at the local Strudel REPL.

    Playwright's sync API must only be called from the thread that created it.
    So instead of calling Playwright directly from the setlist background thread,
    we put jobs into a queue and process them on the main thread via pump().
    """

    def __init__(self, url: str = "http://localhost:3009"):
        self.url = url
        self._page = None
        self._browser = None
        self._pw = None
        self._queue = queue.Queue()   # thread-safe job queue

    def connect(self):
        """Launch browser and open the Strudel REPL. Call from main thread."""
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(
            headless=False,
            args=["--autoplay-policy=no-user-gesture-required"],
        )
        ctx = self._browser.new_context(permissions=["microphone"])
        self._page = ctx.new_page()
        self._page.goto(self.url)
        self._page.wait_for_timeout(2500)
        log.info(f"Connected to Strudel REPL at {self.url}")

    def pump(self, timeout: float = 0.05):
        """
        Process one pending browser job if there is one.
        Call this repeatedly from the main thread (e.g. in your input loop).
        """
        try:
            job = self._queue.get(timeout=timeout)
            job()
            self._queue.task_done()
        except queue.Empty:
            pass

    # ── Public API (safe to call from any thread) ──────────────────────────

    def load_and_play(self, code: str):
        """Queue a load+play action to be executed on the main thread."""
        self._queue.put(lambda: self._do_load_and_play(code))

    def stop(self):
        """Queue a stop action to be executed on the main thread."""
        self._queue.put(self._do_stop)

    def close(self):
        if self._browser:
            self._browser.close()
        if self._pw:
            self._pw.stop()
        log.info("Browser closed")

    # ── Internal Playwright calls (main thread only) ───────────────────────

    def _do_load_and_play(self, code: str):
        self._load_code(code)
        time.sleep(0.2)
        # Click the editor to make sure it has focus before sending the keypress
        editor = self._page.query_selector(".cm-content")
        if editor:
            editor.click()
            time.sleep(0.1)
        self._play()

    def _load_code(self, code: str):
        safe = code.replace("\\", "\\\\").replace("`", "\\`").replace("$", "\\$")
        js = f"""
        (() => {{
            const content = document.querySelector('.cm-content');
            if (!content) return 'no editor found';
            const view = content.cmView?.rootView?.view ?? content.cmView?.view;
            if (!view) return 'no cm view';
            view.dispatch({{
                changes: {{
                    from: 0,
                    to: view.state.doc.length,
                    insert: `{safe}`,
                }},
            }});
            return 'ok';
        }})()
        """
        result = self._page.evaluate(js)
        log.debug(f"load_code result: {result}")

    def _play(self):
        self._page.keyboard.press("Control+Enter")
        log.info("▶ play")

    def _do_stop(self):
        self._page.keyboard.press("Control+.")
        log.info("■ stop")


# ---------------------------------------------------------------------------
# Mock bridge for testing without a running Strudel instance
# ---------------------------------------------------------------------------

class MockBridge:
    """Logs actions to console — useful for testing the orchestrator logic."""

    def connect(self):
        print("[MockBridge] connected (no real browser)")

    def pump(self, timeout: float = 0.05):
        time.sleep(timeout)

    def load_and_play(self, code: str):
        print(f"[MockBridge] load_and_play:\n{code[:120]}{'...' if len(code) > 120 else ''}")
        print("[MockBridge] ▶ PLAY")

    def stop(self):
        print("[MockBridge] ■ STOP")

    def close(self):
        print("[MockBridge] closed")