"""Local research persistence; caller must arrange durable storage between runs."""
import json
import os
import tempfile
from pathlib import Path
from research_assessments import record_assessment

def load(path):
    path = Path(path)
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError('INVALID_ASSESSMENT_STORE')
    return data

def append(path, discoveries, **assessment):
    """Single-writer only. Preserve previous records and replace atomically."""
    path = Path(path)
    updated = record_assessment(load(path), discoveries, **assessment)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix='.assessment-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(updated, stream, sort_keys=True, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return updated
