"""Record one real end-to-end user journey through the agentic feedback system:

A detailed ticket with a screenshot attached as evidence, showing it land in the Inbox,
then the agent working live over SSE - real trace, real retrieval, real HITL approvals,
real committed action. After the report lands, the recording tours the rest of the
console: the Inbox list, the Untriaged queue's bulk-select + "run agent" batch feature,
and the Dashboard rollup.

Every click that changes state is a real Playwright interaction against the running
stack, not a jump to an already-finished screen - the point is to prove the thing
works, not just show the UI. A red focus box is drawn around whatever element is
about to be interacted with, so it is obvious on camera what caused what. After every
HITL approval the recording holds on the "Resuming the paused agent run…" state before
cutting away, so the pause -> decision -> resume causality is visible, not implied.
Scrolling to the report is done in small steps with pauses, not a hard jump, so it
reads as someone moving down the page rather than a cut. Text captions are burned in
describing each step (no audio/narration).

    cd backend && uv run python ../e2e/record_demo.py

ffmpeg comes from the imageio_ffmpeg wheel - nothing installed system-wide.
"""

from __future__ import annotations

import re
import subprocess
import sys
import time
from pathlib import Path

import imageio_ffmpeg
from playwright.sync_api import Locator, Page, TimeoutError as PlaywrightTimeoutError, sync_playwright

BASE_URL = "http://localhost:5173"
OUT_DIR = Path(__file__).resolve().parent / "output"
RAW_DIR = OUT_DIR / "raw"
FINAL_PATH = OUT_DIR / "demo.mp4"
EVIDENCE_PATH = Path(__file__).resolve().parent / "fixtures" / "checkout_error.png"
SPEED_FACTOR = 5.0
VIEWPORT = {"width": 1440, "height": 900}
FPS = 30
FONT_FILE = "C:/Windows/Fonts/arial.ttf"
FOCUS_BOX_ID = "__demo_focus_box__"
GATE_TIMEOUT_MS = 600_000

FEEDBACK_TEXT = (
    "I tried to complete my order for the Pro Plan Annual renewal today around 2pm. I added the item "
    "to my cart, went to checkout, entered my card details, and when I clicked Place Order the page "
    "just showed a spinning loader forever and then an error banner appeared saying Something went "
    "wrong processing your order, Error code ORD-500. I tried three times, in Chrome and Safari, same "
    "result every time. I was NOT charged according to my bank app, but I am worried I might be "
    "charged multiple times if I keep retrying. I have attached a screenshot of the exact error I am "
    "seeing. This is blocking my renewal and I need this fixed today."
)


def beat(page: Page, seconds: float) -> None:
    """Hold on the current view so it is readable once the video is sped up."""
    page.wait_for_timeout(int(seconds * 1000))


def escape_drawtext(text: str) -> str:
    # Confirmed live, both required together: an ASCII apostrophe can't be escaped
    # (backslash or not) inside a single-quoted drawtext value - swap in the Unicode
    # right single quote instead. A colon/comma still needs backslash-escaping even
    # though the value is quoted - quoting alone does not protect them here.
    text = text.replace("'", "’")
    return text.replace("\\", "\\\\").replace(":", "\\:").replace(",", "\\,")


def focus_box(page: Page, locator: Locator, pad: int = 6) -> None:
    """Draw a red highlight box around whatever the video is about to interact
    with, so the recording makes clear what caused the next visible change."""
    box = locator.bounding_box()
    if box is None:
        return
    page.evaluate(
        """([b, id, pad]) => {
            let el = document.getElementById(id);
            if (!el) {
                el = document.createElement('div');
                el.id = id;
                el.style.position = 'fixed';
                el.style.border = '4px solid #ff2d2d';
                el.style.borderRadius = '10px';
                el.style.boxShadow = '0 0 0 4px rgba(255,45,45,0.28), 0 0 22px rgba(255,45,45,0.6)';
                el.style.zIndex = '2147483647';
                el.style.pointerEvents = 'none';
                document.body.appendChild(el);
            }
            el.style.left = (b.x - pad) + 'px';
            el.style.top = (b.y - pad) + 'px';
            el.style.width = (b.width + pad * 2) + 'px';
            el.style.height = (b.height + pad * 2) + 'px';
        }""",
        [box, FOCUS_BOX_ID, pad],
    )


def clear_focus_box(page: Page) -> None:
    page.evaluate(f"document.getElementById('{FOCUS_BOX_ID}')?.remove()")


def slow_scroll_to(page: Page, locator: Locator, hold: float = 4.0, steps: int = 14, step_pause: float = 0.45) -> None:
    """Scroll the page down gradually instead of jumping, so the motion still
    reads as someone moving down the page once the video is sped up, not a cut."""
    box = locator.bounding_box()
    if box is None:
        locator.scroll_into_view_if_needed()
        beat(page, hold)
        return
    target_y = max(0.0, box["y"] - 100)
    start_y = page.evaluate("window.scrollY")
    delta = (target_y - start_y) / steps
    for _ in range(steps):
        page.evaluate("(d) => window.scrollBy(0, d)", delta)
        beat(page, step_pause)
    beat(page, hold)


def show_resuming_state(page: Page, hold: float = 3.0) -> None:
    """After a HITL decision is clicked, hold on the 'resuming' state so the
    pause -> decision -> resume causality is visible instead of implied by a cut."""
    resuming = page.get_by_text("Resuming the paused agent run", exact=False)
    try:
        resuming.wait_for(timeout=6_000)
    except PlaywrightTimeoutError:
        return
    focus_box(page, resuming)
    beat(page, hold)
    clear_focus_box(page)


def watch_streaming_reasoning(page: Page) -> None:
    """Box the live "Reasoning" trace line while it is actively growing, so the
    recording proves tokens are streaming into the UI in real time rather than
    appearing all at once. A model turn that calls a tool with no narration first
    has no such line at all - this is best-effort, and skips cleanly if so."""
    reasoning_line = page.get_by_text("Reasoning", exact=True).first
    try:
        reasoning_line.wait_for(timeout=45_000)
    except PlaywrightTimeoutError:
        return
    trace_line = reasoning_line.locator("xpath=ancestor::li[1]")
    for _ in range(5):
        focus_box(page, trace_line)
        beat(page, 0.6)
    clear_focus_box(page)


def show_live_connection(page: Page) -> None:
    """Box the spinner next to "Agent trace" - the concrete, on-screen proof that
    this page holds an open SSE connection and is not a static screenshot."""
    heading = page.get_by_role("heading", name=re.compile("agent trace", re.I))
    try:
        heading.wait_for(timeout=15_000)
    except PlaywrightTimeoutError:
        return
    focus_box(page, heading)
    beat(page, 2.5)
    clear_focus_box(page)


def scroll_to_report(page: Page) -> None:
    page.get_by_text("completed", exact=False).or_(page.get_by_text("Committed actions", exact=False)).first.wait_for(
        timeout=GATE_TIMEOUT_MS
    )
    beat(page, 1.5)
    heading = page.get_by_role("heading", name=re.compile("feedback report", re.I))
    slow_scroll_to(page, heading, hold=3.0)


def highlight_confidence(page: Page) -> None:
    block = page.get_by_text("Confidence", exact=True).locator("xpath=..")
    focus_box(page, block)
    beat(page, 6)
    clear_focus_box(page)


def highlight_summary_and_actions(page: Page) -> None:
    summary_block = page.get_by_text("Summary", exact=True).locator("xpath=..")
    focus_box(page, summary_block)
    beat(page, 8)
    clear_focus_box(page)
    committed = page.get_by_text("Committed actions", exact=False).first
    try:
        committed.scroll_into_view_if_needed(timeout=5_000)
        focus_box(page, committed.locator("xpath=.."))
        beat(page, 6)
        clear_focus_box(page)
    except PlaywrightTimeoutError:
        pass


class Captions:
    """Marks (caption, start, end) in raw-recording seconds, so the caption can be
    burned in at the right spot after the video is sped up. Chapters are the same
    shape but rendered as a bigger banner near the top, marking a new section."""

    def __init__(self) -> None:
        self.t0 = time.monotonic()
        self.marks: list[tuple[str, float, float]] = []
        self.chapters: list[tuple[str, float, float]] = []

    def show(self, page: Page, text: str, fn) -> None:
        start = time.monotonic() - self.t0
        fn(page)
        end = time.monotonic() - self.t0
        self.marks.append((text, start, end))

    def chapter(self, page: Page, text: str, hold: float = 10.0) -> None:
        start = time.monotonic() - self.t0
        beat(page, hold)
        end = time.monotonic() - self.t0
        self.chapters.append((text, start, end))


def record(page: Page) -> tuple[list[tuple[str, float, float]], list[tuple[str, float, float]]]:
    captions = Captions()

    def fill_form(page: Page) -> None:
        page.goto(f"{BASE_URL}/new")
        page.get_by_role("heading", name="New feedback").wait_for()
        captions.chapter(page, "DETAILED TICKET WALKTHROUGH")
        cust = page.locator("#customer_id")
        focus_box(page, cust)
        cust.fill("1")
        beat(page, 0.5)
        page.select_option("#channel", "web_form")
        text_field = page.locator("#text")
        focus_box(page, text_field)
        text_field.fill(FEEDBACK_TEXT)
        beat(page, 1.5)
        evidence_label = page.locator("label[for='evidence']").last
        focus_box(page, evidence_label)
        page.set_input_files("#evidence", str(EVIDENCE_PATH))
        beat(page, 2)
        clear_focus_box(page)

    captions.show(page, "A customer submits a detailed ticket, with a screenshot attached as real evidence", fill_form)

    def submit_and_show_in_inbox(page: Page) -> None:
        btn = page.get_by_role("button", name=re.compile("run the agent", re.I))
        focus_box(page, btn)
        beat(page, 1)
        btn.click()
        page.wait_for_url(re.compile(r"/feedback/\d+"), timeout=150_000)
        clear_focus_box(page)
        beat(page, 1)
        page.goto(BASE_URL)
        page.get_by_role("heading", name="Inbox").wait_for()
        row = page.get_by_text("spinning loader", exact=False).first
        row.wait_for(timeout=30_000)
        focus_box(page, row)
        beat(page, 3)

    captions.show(page, "The new ticket lands in the Inbox immediately, queued for the agent", submit_and_show_in_inbox)

    def open_and_watch_trace_start(page: Page) -> None:
        clear_focus_box(page)
        page.get_by_text("spinning loader", exact=False).first.click()
        page.get_by_text("Agent trace", exact=False).wait_for(timeout=30_000)
        beat(page, 3)

    captions.show(
        page, "Live: the agent reads the screenshot with a vision model, classifies, and grounds itself in retrieved policy", open_and_watch_trace_start
    )

    captions.show(
        page,
        "This page holds a live SSE connection - the spinner is the running proof, not a static screenshot",
        show_live_connection,
    )

    captions.show(
        page,
        "Live again: the same token-by-token streaming, this time while it reasons about the screenshot and retrieved policy",
        watch_streaming_reasoning,
    )

    def wait_for_report_pause(page: Page) -> None:
        page.get_by_role("button", name=re.compile("approve report", re.I)).wait_for(timeout=GATE_TIMEOUT_MS)

    captions.show(
        page, "Live: retrieving customer context and policy via real pgvector similarity search", wait_for_report_pause
    )

    def approve_report(page: Page) -> None:
        btn = page.get_by_role("button", name=re.compile("approve report", re.I))
        focus_box(page, btn)
        beat(page, 4)
        btn.click()
        clear_focus_box(page)
        show_resuming_state(page)

    captions.show(page, "Paused for human approval before the report is finalized - clicking approve", approve_report)

    def wait_for_action_pause_or_done(page: Page) -> None:
        try:
            page.get_by_role("button", name=re.compile("approve action", re.I)).wait_for(timeout=GATE_TIMEOUT_MS)
        except PlaywrightTimeoutError:
            pass

    captions.show(page, "Live: drafting which action to commit, grounded in which policy", wait_for_action_pause_or_done)

    def approve_action_if_present(page: Page) -> None:
        approve_action = page.get_by_role("button", name=re.compile("approve action", re.I))
        try:
            approve_action.wait_for(timeout=10_000)
        except PlaywrightTimeoutError:
            return
        focus_box(page, approve_action)
        beat(page, 4)
        approve_action.click()
        clear_focus_box(page)
        show_resuming_state(page)

    captions.show(
        page, "Paused again before committing the action to the system of record - clicking approve", approve_action_if_present
    )

    captions.show(page, "Done - scrolling down slowly to read the agent's full verdict", scroll_to_report)

    captions.show(
        page,
        "Confidence score, computed from the classifier - below 0.6 forces human review even if the agent does not flag it itself",
        highlight_confidence,
    )

    captions.show(
        page,
        "The summary and committed action are what the CS officer actually reads and acts on",
        highlight_summary_and_actions,
    )

    def visit_inbox(page: Page) -> None:
        page.goto(BASE_URL)
        page.get_by_role("heading", name="Inbox").wait_for(timeout=15_000)
        beat(page, 4)

    captions.show(page, "Every submission lands in the Inbox with its live status, oldest work first", visit_inbox)

    def bulk_select_and_run(page: Page) -> None:
        page.goto(f"{BASE_URL}/queue")
        page.get_by_role("heading", name=re.compile("untriaged queue", re.I)).wait_for(timeout=15_000)
        beat(page, 1.5)
        row_checkboxes = page.locator("label.cursor-pointer input[type=checkbox]")
        count = min(2, row_checkboxes.count())
        for i in range(count):
            checkbox = row_checkboxes.nth(i)
            focus_box(page, checkbox)
            checkbox.check()
            beat(page, 0.8)
        clear_focus_box(page)
        run_btn = page.get_by_role("button", name=re.compile("run agent", re.I))
        focus_box(page, run_btn)
        beat(page, 1.5)
        run_btn.click()
        clear_focus_box(page)

    captions.show(
        page, "Bulk triage: select several untriaged submissions and run the agent across all of them at once", bulk_select_and_run
    )

    def wait_for_bulk_done(page: Page) -> None:
        # "nothing selected" is already on screen before anything is picked, so
        # waiting on it directly would resolve immediately - wait for the actual
        # Running -> Run agent transition instead, so this proves the batch finished.
        page.get_by_role("button", name=re.compile("running", re.I)).wait_for(timeout=15_000)
        page.get_by_role("button", name=re.compile("^run agent$", re.I)).wait_for(timeout=GATE_TIMEOUT_MS)
        beat(page, 3)

    captions.show(
        page, "Live: the agent works through the batch one after another - real runs, not simulated", wait_for_bulk_done
    )

    def visit_dashboard(page: Page) -> None:
        page.goto(f"{BASE_URL}/dashboard")
        page.get_by_role("heading", name="Dashboard").wait_for(timeout=15_000)
        beat(page, 6)

    captions.show(
        page, "Dashboard rolls up category, urgency, and confidence across everything triaged so far", visit_dashboard
    )

    return captions.marks


def ffmpeg() -> str:
    return imageio_ffmpeg.get_ffmpeg_exe()


def probe_duration(path: Path) -> float:
    proc = subprocess.run([ffmpeg(), "-i", str(path)], capture_output=True, text=True)
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", proc.stderr)
    if not match:
        raise RuntimeError(f"could not read duration from {path}")
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def caption_filter(text: str, start: float, end: float) -> str:
    return (
        f"drawtext=text='{escape_drawtext(text)}':fontfile='{escape_drawtext(FONT_FILE)}':"
        f"fontsize=26:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=10:"
        f"x=(w-text_w)/2:y=h-text_h-40:enable='between(t\\,{start:.2f}\\,{end:.2f})'"
    )


def speed_up_with_captions(raw_path: Path, marks: list[tuple[str, float, float]], factor: float, out_path: Path) -> None:
    filters = [f"setpts=PTS/{factor}"]
    for text, start, end in marks:
        filters.append(caption_filter(text, start / factor, end / factor))
    subprocess.run(
        [
            ffmpeg(), "-y", "-i", str(raw_path),
            "-filter:v", ",".join(filters),
            "-an", "-r", str(FPS), "-pix_fmt", "yuv420p",
            str(out_path),
        ],
        check=True,
        capture_output=True,
    )


def main() -> int:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    for stale in RAW_DIR.glob("*.webm"):
        stale.unlink()

    started = time.time()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport=VIEWPORT, record_video_dir=str(RAW_DIR), record_video_size=VIEWPORT)
        page = context.new_page()
        try:
            marks = record(page)
        finally:
            context.close()  # flushes the video file
            browser.close()
    print(f"recorded {time.time() - started:.0f}s of session")
    for text, start, end in marks:
        print(f"  [{start:6.1f}s - {end:6.1f}s] {text}")

    raw_files = sorted(RAW_DIR.glob("*.webm"))
    if not raw_files:
        print("no video produced", file=sys.stderr)
        return 1
    raw_path = raw_files[-1]
    raw_duration = probe_duration(raw_path)
    print(f"raw duration {raw_duration:.1f}s")

    speed_up_with_captions(raw_path, marks, SPEED_FACTOR, FINAL_PATH)
    final_duration = probe_duration(FINAL_PATH)
    print(f"sped {SPEED_FACTOR}x -> wrote {FINAL_PATH} ({final_duration:.1f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
