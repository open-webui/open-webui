"""OpenTelemetry metrics bootstrap for Open WebUI.

This module initialises a MeterProvider that sends metrics to an OTLP
collector. The collector is responsible for exposing a Prometheus
`/metrics` endpoint – WebUI does **not** expose it directly.

Metrics collected:

* http.server.requests (counter)
* http.server.duration (histogram, milliseconds)

Attributes used: http.method, http.route, http.status_code

If you wish to add more attributes (e.g. user-agent) you can, but beware of
high-cardinality label sets.
"""

from __future__ import annotations

import datetime
import logging
import time
from base64 import b64encode
from typing import Dict, Iterable, List, Optional

from fastapi import FastAPI
from open_webui.env import (
    OTEL_METRICS_BASIC_AUTH_PASSWORD,
    OTEL_METRICS_BASIC_AUTH_USERNAME,
    OTEL_METRICS_EXPORT_INTERVAL_MILLIS,
    OTEL_METRICS_EXPORTER_OTLP_ENDPOINT,
    OTEL_METRICS_EXPORTER_OTLP_INSECURE,
    OTEL_METRICS_OTLP_SPAN_EXPORTER,
    OTEL_SERVICE_NAME,
)
from open_webui.models.users import User
from opentelemetry import metrics
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import (
    OTLPMetricExporter,
)
from opentelemetry.exporter.otlp.proto.http.metric_exporter import (
    OTLPMetricExporter as OTLPHttpMetricExporter,
)
from opentelemetry.instrumentation.asgi import get_host_port_url_tuple
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import (
    PeriodicExportingMetricReader,
)
from opentelemetry.sdk.metrics.view import View
from opentelemetry.sdk.resources import Resource
from opentelemetry.util.http import get_excluded_urls
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger(__name__)


# OTel gauge callbacks run synchronously on a collection thread, so use the sync DB engine.


def _count_total_users(db_engine: Engine) -> Optional[int]:
    """Return the total number of registered users (sync)."""
    with Session(db_engine) as session:
        return session.execute(select(func.count()).select_from(User).filter(User.archived_at.is_(None))).scalar()


def _count_active_users(db_engine: Engine) -> Optional[int]:
    """Return the number of users active within the last 3 minutes (sync)."""
    three_minutes_ago = int(time.time()) - 180
    with Session(db_engine) as session:
        return session.execute(
            select(func.count())
            .select_from(User)
            .filter(User.archived_at.is_(None), User.last_active_at >= three_minutes_ago)
        ).scalar()


def _count_users_active_today(db_engine: Engine) -> Optional[int]:
    """Return the number of users active since midnight today (sync)."""
    now = int(datetime.datetime.now().timestamp())
    today_midnight = now - (now % 86400)
    with Session(db_engine) as session:
        return session.execute(
            select(func.count())
            .select_from(User)
            .filter(User.archived_at.is_(None), User.last_active_at > today_midnight)
        ).scalar()


def _build_meter_provider(resource: Resource) -> MeterProvider:
    """Return a configured MeterProvider."""
    headers = {}
    if OTEL_METRICS_BASIC_AUTH_USERNAME and OTEL_METRICS_BASIC_AUTH_PASSWORD:
        auth_string = f'{OTEL_METRICS_BASIC_AUTH_USERNAME}:{OTEL_METRICS_BASIC_AUTH_PASSWORD}'
        auth_header = b64encode(auth_string.encode()).decode()
        headers = {'authorization': f'Basic {auth_header}'}

    # Periodic reader pushes metrics over OTLP/gRPC to collector
    if OTEL_METRICS_OTLP_SPAN_EXPORTER == 'http':
        readers: List[PeriodicExportingMetricReader] = [
            PeriodicExportingMetricReader(
                OTLPHttpMetricExporter(endpoint=OTEL_METRICS_EXPORTER_OTLP_ENDPOINT, headers=headers),
                export_interval_millis=OTEL_METRICS_EXPORT_INTERVAL_MILLIS,
            )
        ]
    else:
        readers: List[PeriodicExportingMetricReader] = [
            PeriodicExportingMetricReader(
                OTLPMetricExporter(
                    endpoint=OTEL_METRICS_EXPORTER_OTLP_ENDPOINT,
                    insecure=OTEL_METRICS_EXPORTER_OTLP_INSECURE,
                    headers=headers,
                ),
                export_interval_millis=OTEL_METRICS_EXPORT_INTERVAL_MILLIS,
            )
        ]

    # Optional view to limit cardinality: drop user-agent etc.
    views: List[View] = [
        View(
            instrument_name='http.server.duration',
            attribute_keys=['http.method', 'http.route', 'http.status_code'],
        ),
        View(
            instrument_name='http.server.requests',
            attribute_keys=['http.method', 'http.route', 'http.status_code'],
        ),
        View(
            instrument_name='webui.users.total',
        ),
        View(
            instrument_name='webui.users.active',
        ),
        View(
            instrument_name='webui.users.active.today',
        ),
    ]

    provider = MeterProvider(
        resource=resource,
        metric_readers=list(readers),
        views=views,
    )
    return provider


def setup_metrics(app: FastAPI, resource: Resource, db_engine: Engine) -> None:
    """Attach OTel metrics middleware to *app* and initialise provider."""

    metrics.set_meter_provider(_build_meter_provider(resource))
    meter = metrics.get_meter(__name__)

    # Instruments
    request_counter = meter.create_counter(
        name='http.server.requests',
        description='Counts the total number of inbound HTTP requests.',
        unit='1',
    )
    duration_histogram = meter.create_histogram(
        name='http.server.duration',
        description='Measures the duration of inbound HTTP requests.',
        unit='ms',
    )

    # Gauge callbacks use the sync DB engine on OTel's collection thread.

    def observe_total_users(
        options: metrics.CallbackOptions,
    ) -> Iterable[metrics.Observation]:
        try:
            value = _count_total_users(db_engine)
            if value is not None:
                yield metrics.Observation(value=value)
        except Exception:
            logger.debug('Failed to observe total users', exc_info=True)

    def observe_active_users(
        options: metrics.CallbackOptions,
    ) -> Iterable[metrics.Observation]:
        try:
            value = _count_active_users(db_engine)
            if value is not None:
                yield metrics.Observation(value=value)
        except Exception:
            logger.debug('Failed to observe active users', exc_info=True)

    def observe_users_active_today(
        options: metrics.CallbackOptions,
    ) -> Iterable[metrics.Observation]:
        try:
            value = _count_users_active_today(db_engine)
            if value is not None:
                yield metrics.Observation(value=value)
        except Exception:
            logger.debug('Failed to observe users active today', exc_info=True)

    meter.create_observable_gauge(
        name='webui.users.total',
        description='Total number of registered users',
        unit='users',
        callbacks=[observe_total_users],
    )

    meter.create_observable_gauge(
        name='webui.users.active',
        description='Number of currently active users',
        unit='users',
        callbacks=[observe_active_users],
    )

    meter.create_observable_gauge(
        name='webui.users.active.today',
        description='Number of users active since midnight today',
        unit='users',
        callbacks=[observe_users_active_today],
    )

    # OTEL_PYTHON_FASTAPI_EXCLUDED_URLS, shared with traces
    excluded_urls = get_excluded_urls('FASTAPI')

    def _record(scope: Scope, status_code: int, start_time: float) -> None:
        elapsed_ms = (time.perf_counter() - start_time) * 1000.0

        # Route template e.g. "/items/{item_id}" instead of real path.
        route = scope.get('route')
        # FastAPI 0.137+ keeps the include_router prefix only on the selected route context.
        route_context = scope.get('fastapi', {}).get('effective_route_context')
        route_path = getattr(route_context or route, 'path', None)

        attrs: Dict[str, str | int] = {
            'http.method': scope['method'],
            'http.status_code': status_code,
        }
        if route_path:
            attrs['http.route'] = route_path

        request_counter.add(1, attrs)
        duration_histogram.record(elapsed_ms, attrs)

    class _MetricsMiddleware:
        def __init__(self, app: ASGIApp) -> None:
            self.app = app

        async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
            if scope['type'] != 'http':
                await self.app(scope, receive, send)
                return

            _, _, url = get_host_port_url_tuple(scope)
            if excluded_urls.url_disabled(url):
                await self.app(scope, receive, send)
                return

            start_time = time.perf_counter()
            recorded = False

            async def send_wrapper(message: Message) -> None:
                nonlocal recorded
                # Record at response start so streaming duration measures time to headers, not stream lifetime.
                if message['type'] == 'http.response.start':
                    recorded = True
                    _record(scope, message['status'], start_time)
                await send(message)

            try:
                await self.app(scope, receive, send_wrapper)
            except Exception:
                if not recorded:
                    _record(scope, 500, start_time)
                raise

    app.add_middleware(_MetricsMiddleware)
