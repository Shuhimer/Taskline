"""Background loops that run inside the API process.

Every loop reports to `job_heartbeats` through `heartbeat`, and `ops.JOBS` / `ops.optional_jobs()` list what
the status panel and the readiness check expect. Add a new loop here and to one of those lists together.
The document worker runs in its own process (`document_search.py worker`) and reports `document_worker`.
"""
import asyncio
import logging
import os

log = logging.getLogger(__name__)


async def _cleanup(main):
    # Refresh any stale heartbeat from a previous deployment before the first hourly wait.
    while True:
        try:
            await asyncio.to_thread(main.purge_agent_history)
            await asyncio.to_thread(main.heartbeat, "cleanup", 3600)
        except Exception:
            log.exception("Failed to purge expired agent history")
            await asyncio.to_thread(main.heartbeat, "cleanup", 3600, "purge failed")
        await asyncio.sleep(3600)


async def _overview_fallback(main):
    """Leave file extraction to the worker. Only consume overdue overview jobs."""
    if os.getenv("TASKLINE_WIKI_API_FALLBACK", "true").lower() != "true":
        return
    while main.document_wiki.generation_available():
        await asyncio.sleep(3)
        try:
            await asyncio.to_thread(main.document_wiki.process_one, grace_seconds=8)
            await asyncio.to_thread(main.heartbeat, "overview_generation", 60)
        except Exception:
            log.exception("Could not process queued project overview")
            await asyncio.to_thread(main.heartbeat, "overview_generation", 60, "overview generation failed")


def loops(main):
    """The coroutines to run for the lifetime of the API process, by heartbeat name."""
    return {
        "cleanup": _cleanup(main),
        "overview_generation": _overview_fallback(main),
        "deadline_reminders": main.notifications.reminder_loop(main.connect, main.heartbeat),
        "notification_delivery": main.external_notifications.delivery_loop(main.connect, main.heartbeat),
        "recurring_scheduler": main.recurring.scheduler_loop(main),
    }


def start(main):
    return [asyncio.create_task(coroutine, name=f"taskline:{name}") for name, coroutine in loops(main).items()]


async def stop(tasks):
    for task in tasks:
        task.cancel()
    for task in tasks:
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception:
            log.exception("Background job %s ended with an error", task.get_name())
