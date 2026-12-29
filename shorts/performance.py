"""Append small per-run measurements. No prompts, model responses or credentials."""
import json
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar

_current = ContextVar('oracle_metrics', default=None)


@contextmanager
def run(folder):
    token = _current.set((folder / 'performance.jsonl', uuid.uuid4().hex))
    try:
        with measure('run'):
            yield
    finally:
        _current.reset(token)


@contextmanager
def measure(stage, **fields):
    start = time.perf_counter()
    try:
        yield fields
    except BaseException as exc:
        fields['error'] = type(exc).__name__
        raise
    finally:
        if _current.get():
            path, key = _current.get()
            row = dict(run=key, stage=stage, seconds=round(time.perf_counter()-start, 5), **fields)
            with path.open('a') as stream:
                stream.write(json.dumps(row, separators=(',', ':'))+'\n')
