#!/usr/bin/env python3
"""Capture a non-secret before/after release snapshot for Lab 8 evidence."""

from __future__ import annotations

import argparse
import json
import subprocess
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


def fetch(url: str) -> dict:
    request = urllib.request.Request(
        url, headers={"User-Agent": "fishing-firm-release-snapshot/1.0"}
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            body = response.read().decode("utf-8", errors="replace")
            try:
                payload = json.loads(body)
            except json.JSONDecodeError:
                payload = {"text": body}
            return {"status_code": response.status, "payload": payload}
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            payload = {"text": body}
        return {"status_code": error.code, "payload": payload}
    except (urllib.error.URLError, TimeoutError) as error:
        return {"status_code": None, "error": type(error).__name__}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--output", required=True, help="Output JSON file path")
    args = parser.parse_args()
    base_url = args.url.rstrip("/")
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        commit = "unknown"

    metrics_response = fetch(f"{base_url}/metrics")
    metrics_text = metrics_response.get("payload", {}).get("text", "")
    metric_families = (
        "fishing_firm_http_requests_total",
        "fishing_firm_http_errors_total",
        "fishing_firm_http_request_duration_seconds_count",
        "fishing_firm_app_ready",
        "fishing_firm_catches_created_total",
    )
    snapshot = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "repository_commit": commit,
        "base_url": base_url,
        "health": fetch(f"{base_url}/health"),
        "version": fetch(f"{base_url}/version"),
        "metrics_endpoint_status": metrics_response.get("status_code"),
        "metrics_samples": [
            line for line in metrics_text.splitlines()
            if line
            and not line.startswith("#")
            and any(line.startswith(name) for name in metric_families)
        ],
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n")
    print(f"Release state written to {output}")
    print(f"Health HTTP status: {snapshot['health']['status_code']}")
    version = snapshot["version"].get("payload", {})
    print(f"Application version: {version.get('version', 'unavailable')}")
    healthy = snapshot["health"]["status_code"] == 200
    versioned = snapshot["version"]["status_code"] == 200
    metered = snapshot["metrics_endpoint_status"] == 200
    return 0 if healthy and versioned and metered else 1


if __name__ == "__main__":
    raise SystemExit(main())
