from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.metrics import MetricsRegistry, registry
from app.main import create_app


@pytest.fixture()
def client(settings: Settings) -> Iterator[TestClient]:
    registry.reset()
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def test_metrics_endpoint_exposes_counters_and_histogram(client: TestClient) -> None:
    client.get("/healthz")
    response = client.get("/")
    assert response.status_code == 200
    body = client.get("/metrics").text
    assert "quantdesk_http_requests_total" in body
    assert "quantdesk_http_request_duration_seconds_bucket" in body
    assert 'route="/"' in body
    # health probes and the scrape itself are excluded to avoid noise/cardinality
    assert 'route="/healthz"' not in body
    assert 'route="/metrics"' not in body


def test_registry_counts_buckets_and_renders_sum() -> None:
    metrics = MetricsRegistry()
    metrics.observe(method="GET", path="/api/v1/x", status=200, seconds=0.003)
    metrics.observe(method="GET", path="/api/v1/x", status=200, seconds=0.4)
    body = metrics.render()
    assert 'quantdesk_http_requests_total{method="GET",route="/api/v1/x",status="200"} 2' in body
    assert 'le="0.005"} 1' in body
    assert 'le="0.5"} 2' in body
    assert 'quantdesk_http_request_duration_seconds_count{method="GET",route="/api/v1/x"} 2' in body
    metrics.reset()
    assert "quantdesk_http_requests_total" in metrics.render()
