import atexit
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

temporary = TemporaryDirectory()
os.environ["DATABASE_URL"] = os.environ.get("AGENTOPS_TEST_DATABASE_URL") or f"sqlite:///{Path(temporary.name, 'tests.db').as_posix()}"
os.environ["INLINE_WORKER"] = "true"
os.environ["REDIS_URL"] = os.environ.get("AGENTOPS_TEST_REDIS_URL", "")
os.environ["PRODUCTION"] = "false"
os.environ["ENCRYPTION_KEY"] = "suB0_25gFyCt4QShvGSsv8vR0Eobp6VCS4BHHkYP4fo="

from fastapi.testclient import TestClient
from app.core import Base, engine
from app.main import app, local_limits

atexit.register(temporary.cleanup)
atexit.register(engine.dispose)


@pytest.fixture
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    local_limits.clear()
    with TestClient(app) as client:
        yield client
