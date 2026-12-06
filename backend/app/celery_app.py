from celery import Celery

from .config import settings

celery_app = Celery(
    "revguard_worker",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_RESULT_BACKEND,
)

celery_app.conf.update(
    # Serialization
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    # Timezone
    timezone="UTC",
    enable_utc=True,
    # Tracking + visibility for long-running QA tasks (30-120s)
    task_track_started=True,
    task_time_limit=600,
    task_soft_time_limit=580,
    # Worker fairness for long tasks
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    # Queues
    task_default_queue="revguard_default",
)

# Periodic maintenance (run by celery beat; docker-compose starts the worker
# with -B). Both tasks are idempotent and safe to run repeatedly.
celery_app.conf.beat_schedule = {
    # Retry durably-queued memory writes (backoff is enforced per row).
    "drain-memory-queue": {
        "task": "app.graph_worker.drain_memory_queue",
        "schedule": 60.0,
    },
    # Enforce memory retention/compaction (bounded growth per node).
    "compact-memory": {
        "task": "app.graph_worker.compact_memory",
        "schedule": 6 * 60 * 60.0,
    },
}

# Ensure our tasks modules are discovered
celery_app.autodiscover_tasks([
    "app.worker", "app.explore_worker", "app.graph_worker", "app.repo_worker",
])
