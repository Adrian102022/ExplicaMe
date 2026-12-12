"""Real timing of each production step, recorded only while the worker actually runs it.

The workflow view in the browser reads these entries. Nothing here estimates progress:
an entry is "running" when the call starts and "done" or "failed" when it returns.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from backend.services.openrouter import collect_calls

# Order of the steps in the production. Starting a step clears entries of later steps
# left from an earlier attempt, so a retry never shows stale results.
ORDER = ("interpret", "solve", "verify", "teach", "materials", "script", "save_package",
         "voice", "render", "save_video")

_target = ContextVar("explicame_timeline", default=None)


def now():
    return datetime.now(UTC).isoformat()


@contextmanager
def recording(store, project_id):
    token = _target.set((store, project_id))
    try:
        yield
    finally:
        _target.reset(token)


@contextmanager
def step(key):
    """Mark `key` as running, then done with the info the caller adds, or failed if it raises."""
    target = _target.get()
    info = {}
    if target is None:
        yield info
        return
    store, project_id = target
    store.record_step(project_id, key, {"state": "running", "started": now()})
    with collect_calls() as calls:
        try:
            yield info
        except BaseException:
            if calls:
                info.setdefault("calls", calls)
            store.record_step(project_id, key, {"state": "failed", "finished": now(), "info": info})
            raise
    if calls:
        info.setdefault("calls", calls)
    store.record_step(project_id, key, {"state": "done", "finished": now(), "info": info})


def skipped(key, reason):
    """A step that does not apply to this problem, such as calculating a conceptual question."""
    target = _target.get()
    if target is not None:
        target[0].record_step(target[1], key, {"state": "skipped", "finished": now(), "info": {"reason": reason}})


def inline(key, **info):
    """A step that has no separate call: its result arrived inside the previous one."""
    target = _target.get()
    if target is not None:
        stamp = now()
        target[0].record_step(target[1], key, {"state": "done", "started": stamp, "finished": stamp,
                                               "inline": True, "info": info})
