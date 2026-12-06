"""The memory maintenance tasks must actually be scheduled by celery beat."""

from app.celery_app import celery_app
from app import graph_worker  # noqa: F401  (registers the tasks)


def test_memory_tasks_are_scheduled_and_registered():
    sched = celery_app.conf.beat_schedule
    names = {entry["task"] for entry in sched.values()}
    assert {"app.graph_worker.drain_memory_queue",
            "app.graph_worker.compact_memory"} <= names
    for entry in sched.values():
        assert entry["task"] in celery_app.tasks
        assert entry["schedule"] > 0
