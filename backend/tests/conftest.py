"""Shared test fixtures.

Each test gets its own SQLite database, created by running the real Alembic
migrations (so the migrations themselves are tested on every run).
"""

from __future__ import annotations

import os

# Must be set before the app is imported.
os.environ.update(
    {
        "APP_ENV": "test",
        "LLM_PROVIDER": "fake",
        "WORKER_ENABLED": "false",
        "META_APP_SECRET": "test-app-secret",
        "META_VERIFY_TOKEN": "test-verify-token",
        "JWT_SECRET": "test-jwt-secret-that-is-long-enough-for-hs256",
        "LOG_JSON": "true",
        "WORKER_BACKOFF_BASE_SECONDS": "5",
        "WORKER_MAX_ATTEMPTS": "3",
        "SHEETS_MODE": "off",
        "ALERTS_MODE": "log",
        "API_RATE_LIMIT_PER_MINUTE": "100000",  # tests call fast; test_week13 checks the real limit
    }
)

import json  # noqa: E402
import shutil  # noqa: E402
from collections.abc import Iterator  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import Any  # noqa: E402

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app.handlers  # noqa: E402,F401 - register handlers before any test snapshots the router
from app.config import BACKEND_DIR, get_settings  # noqa: E402
from app.db.session import init_engine, session_scope  # noqa: E402
from app.router import dispatcher  # noqa: E402
from app.webhooks.signature import SIGNATURE_HEADER, compute_signature  # noqa: E402

TEST_PASSWORD = "correct-horse-battery"


def run_migrations(db_url: str) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.attributes["database_url"] = db_url
    command.upgrade(cfg, "head")


@pytest.fixture(scope="session")
def template_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("template") / "template.db"
    run_migrations(f"sqlite:///{path.as_posix()}")
    return path


@pytest.fixture(autouse=True)
def db_url(tmp_path: Path, template_db: Path) -> Iterator[str]:
    path = tmp_path / "test.db"
    shutil.copy(template_db, path)
    url = f"sqlite:///{path.as_posix()}"
    get_settings.cache_clear()
    os.environ["DATABASE_URL"] = url
    os.environ["BACKUP_DIR"] = str(tmp_path / "backups")
    init_engine(url)
    yield url
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def fresh_clients() -> Iterator[None]:
    """New fake WhatsApp/Meta/LLM/embedding clients for every test."""
    from app.integrations.factory import reset_clients
    from app.llm.factory import get_llm_client
    from app.rag.retrieve import get_embedding_client

    for clear in (reset_clients, get_llm_client.cache_clear, get_embedding_client.cache_clear):
        clear()
    yield
    for clear in (reset_clients, get_llm_client.cache_clear, get_embedding_client.cache_clear):
        clear()


@pytest.fixture
def catalog(user):  # noqa: ANN001, ANN201
    """The sample catalog imported for the test user."""
    from app.catalog.loader import import_catalog, load_catalog_file

    with session_scope() as s:
        import_catalog(s, user.business_id, load_catalog_file(get_settings().catalog_path))
    return user


@pytest.fixture(autouse=True)
def quiet_ops() -> Iterator[None]:
    """Week 11: errors logged by earlier tests must not count against this one's health."""
    from app.ops.errors import RECENT_ERRORS
    from app.worker import heartbeat

    RECENT_ERRORS.clear()
    heartbeat.reset()
    yield
    RECENT_ERRORS.clear()


@pytest.fixture(autouse=True)
def isolated_handlers() -> Iterator[None]:
    saved = dict(dispatcher._HANDLERS)
    yield
    dispatcher._HANDLERS.clear()
    dispatcher._HANDLERS.update(saved)


@pytest.fixture
def client() -> Iterator[TestClient]:
    from app.main import create_app

    with TestClient(create_app()) as c:
        yield c


def register_business(email: str, password: str = TEST_PASSWORD, business_name: str = "", category: str = ""):  # noqa: ANN201
    """A business with its first admin; returns the admin (who has .business_id)."""
    from app.services.team import BusinessService

    with session_scope() as s:
        return BusinessService(s).register(
            admin_email=email, admin_password=password, business_name=business_name, product_category=category
        )


def add_member(business_id: str, email: str, role: str = "salesperson", password: str = TEST_PASSWORD):  # noqa: ANN201
    """Another person in the business, with a normal (not temporary) password."""
    from app.auth.security import hash_password
    from app.db.models import User
    from app.repositories.users import UserRepository

    with session_scope() as s:
        return UserRepository(s, business_id).add(
            User(
                email=email,
                name=email.split("@")[0].title(),
                role=role,
                password_hash=hash_password(password),
            )
        )


def login(client: TestClient, email: str, password: str = TEST_PASSWORD) -> dict[str, str]:
    resp = client.post("/api/auth/login", data={"username": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.fixture
def user():  # noqa: ANN201
    """The admin of the test business (the account every test before Week 7 used)."""
    return register_business("Owner@Example.com", TEST_PASSWORD, "Test Store", "Kitchen appliances")


@pytest.fixture
def salesperson(user):  # noqa: ANN001, ANN201
    return add_member(user.business_id, "ravi@example.com")


@pytest.fixture
def sales_headers(client: TestClient, salesperson) -> dict[str, str]:  # noqa: ANN001
    return login(client, salesperson.email)


@pytest.fixture
def auth_headers(client: TestClient, user) -> dict[str, str]:  # noqa: ANN001
    return login(client, user.email)


def signed_post(
    client: TestClient, path: str, payload: dict[str, Any] | bytes, secret: str = "test-app-secret"
):  # noqa: ANN201
    body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    return client.post(
        path,
        content=body,
        headers={"Content-Type": "application/json", SIGNATURE_HEADER: compute_signature(body, secret)},
    )
