from __future__ import annotations

import json
import uuid
import logging

import app.main as app_module
from app.main import APP_READY, app


def test_request_id_is_returned_and_logged_as_json(client, caplog):
    request_id = "9f4f28c4-5bd1-4a2d-b7fd-39cc970fdd5f"
    with caplog.at_level(logging.INFO, logger="fishing_firm.access"):
        response = client.get("/api/boats", headers={"X-Request-ID": request_id})

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == request_id
    records = [record for record in caplog.records if record.name == "fishing_firm.access"]
    assert records
    payload = json.loads(records[-1].message)
    assert payload["event_type"] == "http_request"
    assert payload["level"] == "INFO"
    assert payload["operation"] == "GET /api/boats"
    assert payload["request_id"] == request_id
    assert payload["method"] == "GET"
    assert payload["path"] == "/api/boats"
    assert payload["status_code"] == 200
    assert payload["result"] == "success"
    assert "duration_ms" in payload
    assert "timestamp" in payload


def test_request_logging_does_not_include_query_or_authorization_secrets(client, caplog):
    query_secret = "query-secret-must-not-be-logged"
    header_secret = "header-secret-must-not-be-logged"
    cookie_secret = "cookie-secret-must-not-be-logged"
    body_secret = "body-secret-must-not-be-logged"
    with caplog.at_level(logging.INFO, logger="fishing_firm.access"):
        response = client.post(
            f"/api/boats?access_token={query_secret}",
            headers={
                "Authorization": f"Bearer {header_secret}",
                "Cookie": f"session={cookie_secret}",
            },
            json={"name": body_secret, "registration_no": "REDACT-01", "capacity_kg": 0},
        )

    assert response.status_code == 422
    app_records = [
        record.message
        for record in caplog.records
        if record.name == "fishing_firm.access"
    ]
    assert app_records
    app_log_text = "\n".join(app_records)
    assert query_secret not in app_log_text
    assert header_secret not in app_log_text
    assert cookie_secret not in app_log_text
    assert body_secret not in app_log_text
    assert "access_token" not in app_log_text


def test_metrics_endpoint_exposes_http_and_business_metrics(client):
    client.get("/api/boats")
    response = client.get("/metrics")

    assert response.status_code == 200
    assert "text/plain" in response.headers["content-type"]
    assert "fishing_firm_http_requests_total" in response.text
    assert "fishing_firm_http_errors_total" in response.text
    assert "fishing_firm_http_request_duration_seconds_bucket" in response.text
    assert "fishing_firm_app_ready" in response.text
    assert "fishing_firm_catches_created_total" in response.text
    assert "fishing_firm_app_ready 1.0" in response.text


def test_http_error_counter_increments_for_failed_request(client):
    def error_count() -> float:
        metrics = client.get("/metrics").text
        prefix = (
            'fishing_firm_http_errors_total{method="POST",operation="/api/boats",'
            'status_code="422"}'
        )
        for line in metrics.splitlines():
            if line.startswith(prefix):
                return float(line.rsplit(" ", 1)[1])
        return 0.0

    before = error_count()
    response = client.post("/api/boats", json={"name": "invalid"})
    after = error_count()

    assert response.status_code == 422
    assert after == before + 1


def test_successful_catch_creation_increments_business_metric(client):
    boat = client.post(
        "/api/boats",
        json={"name": "Metrics boat", "registration_no": "MET-01", "capacity_kg": 200},
    ).json()
    crew = client.post(
        "/api/crews", json={"name": "Metrics crew", "captain": "Metrics captain"}
    ).json()
    fish = client.post("/api/fish-types", json={"name": "Metrics fish"}).json()
    trip = client.post(
        "/api/trips",
        json={"boat_id": boat["id"], "crew_id": crew["id"], "departure_date": "2026-10-01"},
    ).json()
    response = client.post(
        "/api/catches",
        json={"trip_id": trip["id"], "fish_type_id": fish["id"], "cans": 2, "weight_kg": 25},
    )

    assert response.status_code == 201
    metrics = client.get("/metrics").text
    assert "fishing_firm_catches_created_total" in metrics
    value_line = next(
        line for line in metrics.splitlines()
        if line.startswith("fishing_firm_catches_created_total ")
    )
    assert float(value_line.rsplit(" ", 1)[1]) >= 1.0


def test_invalid_request_id_is_replaced_with_generated_uuid(client):
    response = client.get("/api/boats", headers={"X-Request-ID": "not-a-uuid"})

    assert response.status_code == 200
    generated_id = response.headers["X-Request-ID"]
    assert str(uuid.UUID(generated_id)) == generated_id


def test_exception_text_is_not_written_to_request_log(client, caplog):
    secret_error = "database-password-must-not-appear-in-logs"
    route_path = "/_test/secret-exception"

    def raise_secret_error():
        raise RuntimeError(secret_error)

    app.add_api_route(route_path, raise_secret_error, methods=["GET"], include_in_schema=False)
    try:
        with caplog.at_level(logging.ERROR, logger="fishing_firm.access"):
            response = client.get(route_path)
    finally:
        app.router.routes[:] = [
            route for route in app.router.routes if getattr(route, "path", None) != route_path
        ]

    assert response.status_code == 500
    assert response.json()["detail"] == "Internal server error"
    logged_messages = "\n".join(
        record.message
        for record in caplog.records
        if record.name == "fishing_firm.access"
    )
    assert secret_error not in logged_messages
    assert "RuntimeError" in logged_messages


def test_metrics_remain_available_and_report_database_not_ready(client, monkeypatch):
    def fail_db_connection():
        raise OSError("database connection contains sensitive details")

    with monkeypatch.context() as patch:
        patch.setattr(app_module.engine, "connect", fail_db_connection)
        response = client.get("/metrics")
        assert response.status_code == 200
        assert "fishing_firm_app_ready 0.0" in response.text
    APP_READY.set(1)
