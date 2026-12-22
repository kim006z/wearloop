import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from wearloop.mock import MockProvider  # noqa: E402
from wearloop.service import WearLoopService  # noqa: E402
from wearloop.store import Store  # noqa: E402


@pytest.fixture()
def store(tmp_path):
    return Store(str(tmp_path / "store.json"))


@pytest.fixture()
def provider(tmp_path):
    return MockProvider(str(tmp_path / "mock_media"))


@pytest.fixture()
def service(tmp_path, store, provider):
    return WearLoopService(store=store, provider=provider, media_dir=str(tmp_path / "media"))


@pytest.fixture()
def app_client(tmp_path):
    import app as app_module

    store = Store(str(tmp_path / "api" / "store.json"))
    application = app_module.create_app(
        {"DATA_DIR": str(tmp_path / "api"), "TESTING_STORE": store, "CLOTHSY_API_KEY": ""}
    )
    application.config.update(TESTING=True)
    with application.test_client() as client:
        yield client
