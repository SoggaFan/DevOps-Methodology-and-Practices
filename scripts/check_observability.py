#!/usr/bin/env python3
"""Check the live API health, request correlation and required Prometheus metrics."""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request

REQUIRED_METRICS = (
    "fishing_firm_http_requests_total",
    "fishing_firm_http_errors_total",
    "fishing_firm_http_request_duration_seconds_bucket",
    "fishing_firm_app_ready",
    "fishing_firm_catches_created_total",
)


def get(url: str) -> tuple[int, dict[str, str], bytes]:
    request = urllib.request.Request(
        url, headers={"User-Agent": "fishing-firm-observability-check/1.0"}
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, dict(response.headers.items()), response.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers.items()), error.read()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000", help="Base URL of the API")
    args = parser.parse_args()
    base_url = args.url.rstrip("/")

    status_code, headers, _ = get(f"{base_url}/health")
    if status_code != 200:
        print(f"[FAIL] /health returned HTTP {status_code}")
        return 1
    print("[PASS] /health")
    request_id = next(
        (value for name, value in headers.items() if name.lower() == "x-request-id"),
        None,
    )
    if not request_id:
        print("[FAIL] X-Request-ID response header is missing")
        return 1
    print("[PASS] request correlation header")

    status_code, _, body = get(f"{base_url}/api/reports/catch-by-fish-type")
    if status_code != 200:
        print(f"[FAIL] business report returned HTTP {status_code}")
        return 1
    try:
        business_report = json.loads(body)
    except json.JSONDecodeError:
        print("[FAIL] business report did not return JSON")
        return 1
    if not isinstance(business_report, list):
        print("[FAIL] business report response is not a list")
        return 1
    print("[PASS] catch-by-fish-type business report")

    status_code, _, body = get(f"{base_url}/metrics")
    if status_code != 200:
        print(f"[FAIL] /metrics returned HTTP {status_code}")
        return 1
    metrics_text = body.decode("utf-8", errors="replace")
    for metric in REQUIRED_METRICS:
        if metric not in metrics_text:
            print(f"[FAIL] required metric is missing: {metric}")
            return 1
        print(f"[PASS] {metric}")

    status_code, _, body = get(f"{base_url}/version")
    if status_code != 200:
        print(f"[FAIL] /version returned HTTP {status_code}")
        return 1
    try:
        version = json.loads(body)
    except json.JSONDecodeError:
        print("[FAIL] /version did not return JSON")
        return 1
    if not version.get("version") or not version.get("commit"):
        print("[FAIL] /version response does not contain version and commit")
        return 1
    print(f"[PASS] /version ({version['version']})")
    print("[PASS] observability checks completed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
