import asyncio
from time import monotonic

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from .core import log_event, settings
from .execution import claim_one, run_execution


def configure_telemetry():
    if settings.otlp_endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        provider = TracerProvider()
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=settings.otlp_endpoint)))
        trace.set_tracer_provider(provider)


async def work(concurrency=4):
    from .analytics import monitor
    active = set()
    last_monitor = 0
    subscriber = None

    async def wait_for_work():
        nonlocal subscriber
        if not settings.redis_url:
            await asyncio.sleep(0.04 if active else 0.4)
            return
        from redis.asyncio import Redis
        try:
            if subscriber is None:
                subscriber = Redis.from_url(settings.redis_url, socket_connect_timeout=1).pubsub()
                await subscriber.subscribe("agentops:jobs")
            await subscriber.get_message(ignore_subscribe_messages=True, timeout=0.04 if active else 0.4)
        except Exception:
            if subscriber is not None:
                await subscriber.aclose()
                subscriber = None
            await asyncio.sleep(1)

    try:
        while True:
            finished = {task for task in active if task.done()}
            for task in finished:
                try:
                    task.result()
                except Exception as error:
                    log_event("worker_task_error", error_type=type(error).__name__)
            active.difference_update(finished)
            try:
                while len(active) < concurrency:
                    execution_id = await asyncio.to_thread(claim_one)
                    if not execution_id:
                        break
                    active.add(asyncio.create_task(run_execution(execution_id)))
                if monotonic() - last_monitor > 30:
                    await asyncio.to_thread(monitor)
                    last_monitor = monotonic()
            except Exception as error:
                log_event("worker_poll_error", error_type=type(error).__name__)
            await wait_for_work()
    finally:
        for task in active:
            task.cancel()
        await asyncio.gather(*active, return_exceptions=True)
        if subscriber is not None:
            await subscriber.aclose()


if __name__ == "__main__":
    import logging
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    configure_telemetry()
    asyncio.run(work())
