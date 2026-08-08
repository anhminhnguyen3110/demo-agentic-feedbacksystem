"""Record a demo of the agentic feedback system and compress it to a fixed length.

Real LLM calls take 1-3 min each and a full HITL round trip (generate_report AND
record_action are both gated) can take 15-20+ min end to end - too long to sit and
wait for live on camera within a 10-minute raw-footage budget. So this script does
NOT submit-and-wait during recording. Run `python e2e/seed_demo_data.py` first to
drive real submissions through the live stack (one approved end to end, one left
awaiting review, one auto-mode) - this script then records a walkthrough of that
real data: Inbox, a completed run's full trace/report/committed action, a pending
approval, the submit form, Queue, Dashboard. Everything shown was produced by a real
run against the real model; only the act of waiting for it is not on camera.

    python e2e/seed_demo_data.py   # ~30-45 min, drives 3 real submissions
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
from playwright.sync_api import Page, sync_playwright

BASE_URL = "http://localhost:5173"
OUT_DIR = Path(__file__).resolve().parent / "output"
RAW_DIR = OUT_DIR / "raw"
FINAL_PATH = OUT_DIR / "demo.mp4"
TARGET_SECONDS = 90.0
VIEWPORT = {"width": 1440, "height": 900}


def beat(page: Page, seconds: float = 1.5) -> None:
    """Hold on the current view so it is readable once the video is sped up."""
    page.wait_for_timeout(int(seconds * 1000))


def record(page: Page) -> None:
    # 1. Inbox - the triage queue a CS officer lands on. Real data from seed_demo_data.py:
    # a completed run, one awaiting review, one auto-mode.
    page.goto(BASE_URL)
    page.get_by_role("heading", name="Inbox").wait_for()
    beat(page, 7)

    # 2. Open the completed happy-path run: full agent trace, grounded report,
    # evidence panel, and the action the agent actually committed after approval.
    page.get_by_text("billed twice", exact=False).first.click()
    page.get_by_text("Feedback report", exact=False).wait_for(timeout=15_000)
    beat(page, 5)
    page.mouse.wheel(0, 500)
    beat(page, 5)
    page.mouse.wheel(0, 500)
    beat(page, 6)

    # 3. Back to inbox, open the item still awaiting review: the pending
    # approve/reject decision, and the data-gap callout for the unmatched customer id.
    page.goto(BASE_URL)
    page.get_by_role("heading", name="Inbox").wait_for()
    beat(page, 2)
    page.get_by_text("export button throws", exact=False).first.click()
    page.get_by_role("button", name=re.compile("approve report", re.I)).wait_for(timeout=15_000)
    beat(page, 6)
    page.mouse.wheel(0, 400)
    beat(page, 5)

    # 4. New feedback: the form, sample runs sidebar, auto-mode toggle.
    page.goto(f"{BASE_URL}/new")
    page.get_by_role("heading", name="New feedback").wait_for()
    beat(page, 4)
    page.get_by_role("button", name=re.compile("churn risk", re.I)).click()
    beat(page, 3)
    page.locator("#auto_mode").check()
    beat(page, 4)

    # 5. Untriaged queue and dashboard - real aggregate stats over the seeded runs.
    page.goto(f"{BASE_URL}/queue")
    page.get_by_role("heading", name="Untriaged queue").wait_for()
    beat(page, 5)

    page.goto(f"{BASE_URL}/dashboard")
    page.get_by_role("heading", name="Dashboard").wait_for()
    beat(page, 7)

    page.goto(BASE_URL)
    page.get_by_role("heading", name="Inbox").wait_for()
    beat(page, 4)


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
