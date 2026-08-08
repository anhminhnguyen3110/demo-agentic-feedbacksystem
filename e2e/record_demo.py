"""Record a demo of the full agentic feedback flow and compress it to a fixed length.

Drives the real stack (frontend + backend + agent + LLM) in a real browser, records
the whole session, then speeds the recording up to exactly TARGET_SECONDS.

    cd backend && uv run python ../e2e/record_demo.py

Requires the stack to be up (`docker compose up -d`) and seeded. ffmpeg comes from
the `imageio-ffmpeg` wheel, so nothing needs to be installed system-wide.
"""

from __future__ import annotations

import re
import subprocess
import sys
import time
from pathlib import Path

import imageio_ffmpeg
from playwright.sync_api import Page, sync_playwright

BASE_URL = "http://localhost:5173"
OUT_DIR = Path(__file__).resolve().parent / "output"
RAW_DIR = OUT_DIR / "raw"
FINAL_PATH = OUT_DIR / "demo.mp4"
TARGET_SECONDS = 90.0
VIEWPORT = {"width": 1440, "height": 900}
# The agent makes several sequential LLM calls per submission; a run legitimately
# takes minutes, so UI waits need to be generous rather than flaky-fast.
AGENT_TIMEOUT_MS = 8 * 60 * 1000


def beat(page: Page, seconds: float = 1.5) -> None:
    """Hold on the current view so it is readable once the video is sped up."""
    page.wait_for_timeout(int(seconds * 1000))


def submit_sample(page: Page, sample_label: str, auto_mode: bool) -> None:
    page.goto(f"{BASE_URL}/new")
    page.get_by_role("heading", name="New feedback").wait_for()
    beat(page)

    page.get_by_role("button", name=re.compile(sample_label, re.I)).click()
    beat(page)

    if auto_mode:
        page.locator("#auto_mode").check()
        beat(page)

    page.get_by_role("button", name=re.compile("run the agent", re.I)).click()
    page.wait_for_url(re.compile(r"/feedback/\d+"), timeout=60_000)


def wait_for_review_or_done(page: Page) -> str:
    """Wait until the run either pauses for human review or finishes on its own."""
    approve = page.get_by_role("button", name=re.compile("approve report", re.I))
    report = page.get_by_text("Feedback report", exact=False)
    deadline = time.time() + AGENT_TIMEOUT_MS / 1000
    while time.time() < deadline:
        if approve.count() > 0:
            return "awaiting_review"
        if report.count() > 0:
            return "completed"
        page.wait_for_timeout(2000)
    raise TimeoutError("agent run did not reach review or completion in time")


def record(page: Page) -> None:
    # 1. Inbox - the triage queue a CS officer lands on.
    page.goto(BASE_URL)
    page.get_by_role("heading", name="Inbox").wait_for()
    beat(page, 2)

    # 2. Human-in-the-loop run: submit, watch the agent, approve the report.
    submit_sample(page, "happy path", auto_mode=False)
    outcome = wait_for_review_or_done(page)
    beat(page, 2)

    if outcome == "awaiting_review":
        page.get_by_role("button", name=re.compile("approve report", re.I)).click()
        page.get_by_text("Feedback report", exact=False).wait_for(timeout=AGENT_TIMEOUT_MS)
    beat(page, 3)
    page.mouse.wheel(0, 600)
    beat(page, 3)

    # 3. Auto-mode run: no approval step, the agent commits the action itself.
    submit_sample(page, "missing customer record", auto_mode=True)
    wait_for_review_or_done(page)
    beat(page, 3)

    # 4. Untriaged queue and dashboard.
    page.goto(f"{BASE_URL}/queue")
    page.get_by_role("heading", name="Untriaged queue").wait_for()
    beat(page, 2)

    page.goto(f"{BASE_URL}/dashboard")
    page.get_by_role("heading", name="Dashboard").wait_for()
    beat(page, 3)

    page.goto(BASE_URL)
    page.get_by_role("heading", name="Inbox").wait_for()
    beat(page, 3)


def probe_duration(ffmpeg: str, path: Path) -> float:
    proc = subprocess.run([ffmpeg, "-i", str(path)], capture_output=True, text=True)
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", proc.stderr)
    if not match:
        raise RuntimeError(f"could not read duration from {path}")
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def speed_up(raw_path: Path, target_seconds: float) -> Path:
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    duration = probe_duration(ffmpeg, raw_path)
    factor = max(duration / target_seconds, 1.0)
    print(f"raw duration {duration:.1f}s -> speeding up {factor:.2f}x to ~{target_seconds:.0f}s")
    FINAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            ffmpeg, "-y", "-i", str(raw_path),
            "-filter:v", f"setpts=PTS/{factor}",
            "-an", "-r", "30", "-pix_fmt", "yuv420p",
            str(FINAL_PATH),
        ],
        check=True,
        capture_output=True,
    )
    return FINAL_PATH


def main() -> int:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    for stale in RAW_DIR.glob("*.webm"):
        stale.unlink()

    started = time.time()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(
            viewport=VIEWPORT,
            record_video_dir=str(RAW_DIR),
            record_video_size=VIEWPORT,
        )
        page = context.new_page()
        try:
            record(page)
        finally:
            context.close()  # flushes the video file
            browser.close()
    print(f"recorded {time.time() - started:.0f}s of session")

    raw_files = sorted(RAW_DIR.glob("*.webm"))
    if not raw_files:
        print("no video produced", file=sys.stderr)
        return 1
    final = speed_up(raw_files[-1], TARGET_SECONDS)
    print(f"wrote {final}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
