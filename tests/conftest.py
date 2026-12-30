import os
import time

import psycopg
import pytest

from invoice_checker import store
from invoice_checker.settings import DEFAULT_DATABASE_URL

TEST_URL = os.getenv("TEST_DATABASE_URL") or DEFAULT_DATABASE_URL + "_test"


@pytest.fixture(scope="session")
def database_url(worker_id) -> str:
    """Create an empty test database, waiting for Postgres to start if needed."""
    server, name = TEST_URL.rsplit("/", 1)
    name = f"{worker_id}_{name}"  # tests run in parallel, so each worker needs its own
    assert name.endswith("_test"), "Tests delete everything, so the database name must end in _test"
    deadline = time.monotonic() + 45
    while True:
        try:
            with psycopg.connect(f"{server}/postgres", autocommit=True, connect_timeout=3) as admin:
                admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
                admin.execute(f'CREATE DATABASE "{name}"')
            return f"{server}/{name}"
        except psycopg.OperationalError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.5)


@pytest.fixture
def db(database_url):
    """A connection to a database with fresh, empty tables."""
    with store.connect(database_url) as connection:
        connection.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        store.create_schema(connection)
        yield connection
