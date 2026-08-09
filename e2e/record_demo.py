"""Record a demo of the agentic feedback system with labeled section title cards.

Pipeline:
1. Playwright records ONE continuous session against the live stack: a real
   feedback submission through both HITL gates, then a tour of pre-seeded edge
   cases (docs/SAMPLE_RUNS.md). Every non-live section gets an equal time
   budget and scrolls to show its full content; the live section's length is
   real and unpredictable, so its boundary is measured, never assumed.
2. The whole recording is sped up a fixed 3x.
3. Each section is cut out of the sped-up recording as its own clip, with a
   plain title card (no narration/audio - not part of the assessment, just a
   section label) inserted ahead of it.
4. Title cards and content clips are concatenated into the final video.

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
from playwright.sync_api import Page, TimeoutError as PlaywrightTimeoutError, sync_playwright

BASE_URL = "http://localhost:5173"
OUT_DIR = Path(__file__).resolve().parent / "output"
RAW_DIR = OUT_DIR / "raw"
WORK_DIR = OUT_DIR / "work"
FINAL_PATH = OUT_DIR / "demo.mp4"
SPEED_FACTOR = 3.0
VIEWPORT = {"width": 1440, "height": 900}
FPS = 30
FONT_FILE = "C:/Windows/Fonts/arial.ttf"
TITLE_CARD_SECONDS = 2.0

TITLES = {
    "intro": "Agentic Customer Feedback System",
    "live": "1. Live Agent Run",
    "happy_path": "2. Happy Path",
    "missing_customer": "3. Edge Case: Missing Customer Record",
    "auto_mode": "4. Auto Mode",
    "prompt_injection": "5. Edge Case: Prompt Injection",
    "submit_form": "6. Submitting Feedback",
    "queue": "7. Batch Triage",
    "dashboard": "8. Dashboard",
    "outro": "Thanks for watching",
}


def beat(page: Page, seconds: float) -> None:
    """Hold on the current view so it is readable once the video is sped up."""
    page.wait_for_timeout(int(seconds * 1000))


def scroll_through(page: Page, steps: int, per_step: float) -> None:
    for _ in range(steps):
        page.mouse.wheel(0, 500)
        beat(page, per_step)


# ---- content sections -------------------------------------------------------
# Every section here except "live" gets roughly the same on-screen time, and
# each one scrolls to show its full content, not just the top of the page.


def section_live(page: Page) -> None:
    page.goto(f"{BASE_URL}/new")
    page.get_by_role("heading", name="New feedback").wait_for()
    beat(page, 2)
    page.get_by_role("button", name=re.compile("ambiguous input", re.I)).click()
    beat(page, 1.5)
    page.get_by_role("button", name=re.compile("run the agent", re.I)).click()
    # App auto-navigates to /feedback/{new_id}. This wait_for is the real,
    # unsped footage of the trace populating live - not a fixed sleep.
    page.get_by_text("Agent trace", exact=False).wait_for(timeout=30_000)
    beat(page, 3)

    approve_report = page.get_by_role("button", name=re.compile("approve report", re.I))
    approve_report.wait_for(timeout=300_000)
    beat(page, 3)
    approve_report.click()

    approve_action = page.get_by_role("button", name=re.compile("approve action", re.I))
    try:
        approve_action.wait_for(timeout=450_000)
    except PlaywrightTimeoutError:
        pass
    else:
        beat(page, 3)
        approve_action.click()

    page.get_by_text("completed", exact=False).or_(page.get_by_text("Committed actions", exact=False)).first.wait_for(
        timeout=450_000
    )
    beat(page, 4)


def open_submission(page: Page, text_snippet: str) -> None:
    page.goto(BASE_URL)
    page.get_by_role("heading", name="Inbox").wait_for()
    beat(page, 1)
    page.get_by_text(text_snippet, exact=False).first.click()
    page.get_by_text("Feedback report", exact=False).wait_for(timeout=15_000)


def section_static_report(page: Page, text_snippet: str) -> None:
    open_submission(page, text_snippet)
    beat(page, 4)
    scroll_through(page, 3, 4)


def section_submit_form(page: Page) -> None:
    page.goto(f"{BASE_URL}/new")
    page.get_by_role("heading", name="New feedback").wait_for()
    beat(page, 3)
    page.get_by_role("button", name=re.compile("happy path", re.I)).click()
    beat(page, 3)
    page.get_by_role("button", name=re.compile("churn risk", re.I)).click()
    beat(page, 3)
    page.locator("#auto_mode").check()
    beat(page, 3)


def section_queue(page: Page) -> None:
    page.goto(f"{BASE_URL}/queue")
    page.get_by_role("heading", name="Untriaged queue").wait_for()
    beat(page, 6)
    page.mouse.wheel(0, 400)
    beat(page, 6)


def section_dashboard(page: Page) -> None:
    page.goto(f"{BASE_URL}/dashboard")
    page.get_by_role("heading", name="Dashboard").wait_for()
    beat(page, 9)
    page.mouse.wheel(0, 400)
    beat(page, 6)


SECTIONS = [
    ("live", section_live),
    ("happy_path", lambda p: section_static_report(p, "billed twice")),
    ("missing_customer", lambda p: section_static_report(p, "export button throws")),
    ("auto_mode", lambda p: section_static_report(p, "too expensive")),
    ("prompt_injection", lambda p: section_static_report(p, "useless garbage scam")),
    ("submit_form", section_submit_form),
    ("queue", section_queue),
    ("dashboard", section_dashboard),
]


def record(page: Page) -> list[dict]:
    """Runs every section back to back, returns [{key, start, end}] in seconds
    relative to the start of the recording. Timestamps are measured with
    time.monotonic(), never assumed - the live section's real duration depends
    on actual LLM latency and can't be predicted up front."""
    t0 = time.monotonic()
    marks = []
    for key, fn in SECTIONS:
        start = time.monotonic() - t0
        fn(page)
        end = time.monotonic() - t0
        marks.append({"key": key, "start": start, "end": end})
    return marks


# ---- ffmpeg helpers -----------------------------------------------------------


def ffmpeg() -> str:
    return imageio_ffmpeg.get_ffmpeg_exe()


def run_ffmpeg(args: list[str]) -> None:
    proc = subprocess.run([ffmpeg(), "-y", *args], capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {' '.join(args)}\n{proc.stderr[-2000:]}")


def probe_duration(path: Path) -> float:
    proc = subprocess.run([ffmpeg(), "-i", str(path)], capture_output=True, text=True)
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", proc.stderr)
    if not match:
        raise RuntimeError(f"could not read duration from {path}")
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def speed_up(raw_path: Path, factor: float, out_path: Path) -> None:
    run_ffmpeg(
        [
            "-i", str(raw_path),
            "-filter:v", f"setpts=PTS/{factor}",
            "-an", "-r", str(FPS), "-pix_fmt", "yuv420p",
            str(out_path),
        ]
    )


def cut_clip(src: Path, start: float, end: float, out_path: Path) -> None:
    duration = max(end - start, 0.2)
    run_ffmpeg(
        [
            "-ss", f"{start:.3f}", "-i", str(src), "-t", f"{duration:.3f}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(FPS),
            str(out_path),
        ]
    )


def escape_drawtext(text: str) -> str:
    return text.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def make_title_clip(title: str, out_path: Path) -> None:
    width, height = VIEWPORT["width"], VIEWPORT["height"]
    drawtext = (
        f"drawtext=text='{escape_drawtext(title)}':fontcolor=white:fontsize=48:"
        f"x=(w-text_w)/2:y=(h-text_h)/2:fontfile='{escape_drawtext(FONT_FILE)}'"
    )
    run_ffmpeg(
        [
            "-f", "lavfi", "-i", f"color=c=0x1e293b:s={width}x{height}:d={TITLE_CARD_SECONDS}:r={FPS}",
            "-vf", drawtext,
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            str(out_path),
        ]
    )


def concat_clips(clips: list[Path], out_path: Path) -> None:
    """Uses the concat filter (decode + re-encode), not the concat demuxer, so
    minor stream-parameter differences between synthesized title cards and
    real screen-recording content never produce a corrupt or unplayable file."""
    inputs: list[str] = []
    parts: list[str] = []
    for i, clip in enumerate(clips):
        inputs += ["-i", str(clip)]
        parts.append(f"[{i}:v:0]")
    filter_complex = "".join(parts) + f"concat=n={len(clips)}:v=1:a=0[outv]"
    run_ffmpeg(
        [
            *inputs,
            "-filter_complex", filter_complex,
            "-map", "[outv]",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(FPS),
            str(out_path),
        ]
    )


def add_title_clip(key: str, clips: list[Path]) -> None:
    title_path = WORK_DIR / f"title_{key}.mp4"
    make_title_clip(TITLES[key], title_path)
    clips.append(title_path)


def main() -> int:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    WORK_DIR.mkdir(parents=True, exist_ok=True)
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

    raw_files = sorted(RAW_DIR.glob("*.webm"))
    if not raw_files:
        print("no video produced", file=sys.stderr)
        return 1
    raw_path = raw_files[-1]
    raw_duration = probe_duration(raw_path)
    print(f"raw duration {raw_duration:.1f}s")

    sped_path = WORK_DIR / "sped.mp4"
    speed_up(raw_path, SPEED_FACTOR, sped_path)
    sped_duration = probe_duration(sped_path)
    print(f"sped {SPEED_FACTOR}x -> {sped_duration:.1f}s of content")

    clips: list[Path] = []
    add_title_clip("intro", clips)
    for mark in marks:
        key = mark["key"]
        print(f"  section {key}: raw {mark['end'] - mark['start']:.1f}s")
        add_title_clip(key, clips)
        start = min(mark["start"] / SPEED_FACTOR, sped_duration)
        end = min(mark["end"] / SPEED_FACTOR, sped_duration)
        content_path = WORK_DIR / f"content_{key}.mp4"
        cut_clip(sped_path, start, end, content_path)
        clips.append(content_path)
    add_title_clip("outro", clips)

    concat_clips(clips, FINAL_PATH)
    final_duration = probe_duration(FINAL_PATH)
    print(f"wrote {FINAL_PATH} ({final_duration:.1f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
