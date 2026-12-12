import os

os.environ.setdefault("TESTING", "1")
os.environ.setdefault("MONGODB_URI", "mongodb://localhost:27017/sentinel_nexus")
os.environ.setdefault("MONGODB_DB_NAME", "sentinel_nexus")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("SECRET_KEY", "test-secret-key")
os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret-key")
os.environ.setdefault("ALLOWED_HOSTS", '["localhost", "127.0.0.1", "testserver"]')

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


def _override_redis():
    class DummyRedis:
        async def ping(self):
            return True

        async def aclose(self):
            return None

    return DummyRedis()


base_app = app
while not hasattr(base_app, "state") and hasattr(base_app, "app"):
    base_app = base_app.app

base_app.state.redis = _override_redis()


def pytest_sessionstart(session):
    pass


import pytest  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


def pytest_sessionfinish(session, exitstatus):
    import gc
    from app.core.rate_limit import reset_limiter_ready
    from app.db.mongo import mongo_manager
    from app.db.realtime import realtime_bus

    reset_limiter_ready()
    try:
        realtime_bus.stop_change_stream()
        mongo_manager.close()
    except Exception:
        pass
    gc.collect()
