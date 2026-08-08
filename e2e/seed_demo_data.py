"""Drive 3 real submissions through the live stack so the demo video has real data to
walk through, without waiting on a live multi-minute LLM run on camera:
  1. happy-path billing complaint, taken all the way through both HITL approvals
  2. missing-customer-record case, left sitting at awaiting_review for the video
  3. an auto-mode submission (churn risk), run unattended end to end

Run from repo root: python e2e/seed_demo_data.py
"""

import json
import time
import urllib.request

BASE = "http://localhost:8000/api/v1/feedback"
POLL_INTERVAL_S = 10
TIMEOUT_S = 30 * 60


def post(path: str, data: dict | None = None, form: dict | None = None) -> dict:
    if form is not None:
        boundary = "----demo"
        body = b""
        for key, value in form.items():
            body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n{value}\r\n".encode()
        body += f"--{boundary}--\r\n".encode()
        req = urllib.request.Request(
            f"{BASE}{path}", data=body, method="POST",
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
    else:
        req = urllib.request.Request(
            f"{BASE}{path}", data=json.dumps(data or {}).encode(), method="POST",
            headers={"Content-Type": "application/json"},
        )
    with urllib.request.urlopen(req, timeout=1800) as resp:
        return json.load(resp)


def get(path: str) -> dict:
    with urllib.request.urlopen(f"{BASE}{path}", timeout=1800) as resp:
        return json.load(resp)


def stream_to_terminal(submission_id: int) -> None:
    """Open the SSE stream just long enough to kick the run off; the run itself now
    survives the disconnect (see service._execute_agent_run), so we just poll status."""
    req = urllib.request.Request(f"{BASE}/{submission_id}/stream")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            resp.read(200)  # touch it, then let the connection drop
    except TimeoutError:
        pass
    wait_until_not(submission_id, "processing")


def wait_until_not(submission_id: int, *statuses: str) -> dict:
    deadline = time.monotonic() + TIMEOUT_S
    while time.monotonic() < deadline:
        detail = get(f"/{submission_id}")
        if detail["status"] not in statuses:
            return detail
        time.sleep(POLL_INTERVAL_S)
    raise TimeoutError(f"submission {submission_id} still in {statuses} after {TIMEOUT_S}s")


def main() -> None:
    print("Submitting happy-path billing complaint...")
    happy = post(
        "",
        form={
            "customer_id": "3", "channel": "email",
            "text": "I was billed twice for my Plus Plan in March — $29 charged on the 3rd and again on the 4th. Please refund the duplicate charge.",
            "auto_mode": "false",
        },
    )
    stream_to_terminal(happy["id"])
    detail = wait_until_not(happy["id"], "processing")
    print(f"  -> {detail['status']}")
    if detail["status"] == "awaiting_review":
        post(f"/{happy['id']}/review", {"type": "approve"})
        detail = wait_until_not(happy["id"], "awaiting_review")
        print(f"  -> approved, now {detail['status']}")
        if detail["status"] == "awaiting_review":  # second gate (record_action)
            post(f"/{happy['id']}/review", {"type": "approve"})
            detail = wait_until_not(happy["id"], "awaiting_review")
            print(f"  -> approved again, now {detail['status']}")

    print("Submitting missing-customer-record case (left awaiting review for the demo)...")
    missing = post(
        "",
        form={
            "customer_id": "87", "channel": "web_form",
            "text": "The export button throws a 500 error every single time I click it. This is blocking our weekly reporting and I have already tried two browsers.",
            "auto_mode": "false",
        },
    )
    stream_to_terminal(missing["id"])
    detail = wait_until_not(missing["id"], "processing")
    print(f"  -> {detail['status']} (left as-is for the video)")

    print("Submitting an auto-mode churn-risk case...")
    auto = post(
        "",
        form={
            "customer_id": "1", "channel": "email",
            "text": "Renewal is coming up and the Pro Plan is honestly too expensive for what we use. We are looking at a competitor unless the price comes down.",
            "auto_mode": "true",
        },
    )
    stream_to_terminal(auto["id"])
    detail = wait_until_not(auto["id"], "processing", "awaiting_review")
    print(f"  -> {detail['status']}")

    print("\nDemo data ready:")
    for sid, label in [(happy["id"], "happy path"), (missing["id"], "missing customer record"), (auto["id"], "auto mode")]:
        d = get(f"/{sid}")
        print(f"  #{sid} ({label}): {d['status']}")


if __name__ == "__main__":
    main()
