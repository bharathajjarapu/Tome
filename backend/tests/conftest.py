import os
import pathlib
import tempfile
import uuid

from sqlalchemy.engine import make_url

# Configure isolated stores before importing Tome.
os.environ["TOME_ENV_FILE"] = ""
folder = pathlib.Path(tempfile.mkdtemp(prefix="tome-"))
name = f"test_{uuid.uuid4().hex}"
url = os.environ.get("TEST_DATABASE_URL")
if url:
    database = make_url(url)
    if database.get_backend_name() != "postgresql" or not database.database:
        raise ValueError("TEST_DATABASE_URL must name a PostgreSQL database")
    if not database.database.endswith("_test"):
        raise ValueError("TEST_DATABASE_URL must name a PostgreSQL database ending in _test")
    database = database.update_query_dict({"options": f"-csearch_path={name}"})
    os.environ["DATABASE_URL"] = database.render_as_string(hide_password=False)
else:
    os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{folder}/test.db"
os.environ["QDRANT_URL"] = os.environ.get("TEST_QDRANT_URL", ":memory:")
os.environ["UPLOAD_DIR"] = str(folder)
os.environ["LLM_API_KEY"] = "test-key"
os.environ["LLM_MODEL"] = "test-model"
os.environ["LLM_BASE_URL"] = "http://llm.test/v1"
os.environ["JWT_SECRET"] = "test-secret-long-enough-for-sha256"

from collections.abc import Callable, Iterator  # noqa: E402
from dataclasses import dataclass  # noqa: E402

import pytest  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from llama_index.core.base.llms.types import (  # noqa: E402
    CompletionResponse,
    CompletionResponseGen,
    LLMMetadata,
)
from llama_index.core.llms.callbacks import llm_completion_callback  # noqa: E402
from llama_index.core.llms.custom import CustomLLM  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402
from sqlalchemy.schema import CreateSchema, DropSchema  # noqa: E402

from alembic import command  # noqa: E402
from tome.core.db import SessionLocal, engine  # noqa: E402
from tome.models import Base, Membership, Project, Team, User  # noqa: E402
from tome.rag import chat as ragchat  # noqa: E402
from tome.rag import store  # noqa: E402

store.COLLECTION = name
ROOT = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session", autouse=True)
def schema() -> Iterator[Config]:
    """Build the schema from the migrations, so every run exercises them."""
    cfg = Config(ROOT / "alembic.ini")
    if url:
        with engine.begin() as conn:
            conn.execute(CreateSchema(name))
    try:
        command.upgrade(cfg, "head")
        yield cfg
        command.downgrade(cfg, "base")
    finally:
        if url:
            with engine.begin() as conn:
                conn.execute(DropSchema(name, cascade=True))


@pytest.fixture(autouse=True)
def cleandb(schema: Config) -> Iterator[None]:
    yield
    with engine.begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())
    # Chunks live outside the database, so they need clearing too.
    store.client().delete_collection(store.COLLECTION)
    store.store.cache_clear()
    store.index.cache_clear()


@pytest.fixture
def db() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session


@pytest.fixture
def client() -> TestClient:
    from tome.main import app

    return TestClient(app)


@dataclass
class Account:
    user: User
    team: Team
    headers: dict[str, str]


@pytest.fixture
def signup(client: TestClient, db: Session) -> Callable[..., Account]:
    """Register a user, log in, and hand back their team plus auth headers."""

    def make(email: str = "sam@example.com", password: str = "correct-horse") -> Account:
        creds = {"email": email, "password": password}
        assert client.post("/auth/register", json=creds).status_code == 201
        token = client.post("/auth/login", json=creds).json()["access_token"]
        user = db.scalars(select(User).where(User.email == email)).one()
        team = db.scalars(
            select(Team).join(Membership, Membership.team_id == Team.id).where(
                Membership.user_id == user.id
            )
        ).one()
        return Account(user, team, {"Authorization": f"Bearer {token}"})

    return make


@pytest.fixture
def newproject(db: Session) -> Callable[..., Project]:
    def make(team: Team, name: str = "Docs") -> Project:
        project = Project(team_id=team.id, name=name)
        db.add(project)
        db.commit()
        return project

    return make


ANSWER = ["Archived ", "logs ", "are ", "kept ", "for ", "ninety ", "days.", " 【", "1】"]


# Module level, because pydantic copies a field default and the recorder must be shared.
ASKED: list[str] = []


class FakeLLM(CustomLLM):
    """Fixed tokens, and a record of every prompt the pipeline built."""

    @property
    def metadata(self) -> LLMMetadata:
        return LLMMetadata(model_name="fake", num_output=64, context_window=4096)

    @llm_completion_callback()
    def complete(
        self, prompt: str, formatted: bool = False, **kwargs: object
    ) -> CompletionResponse:
        ASKED.append(prompt)
        return CompletionResponse(text="".join(ANSWER))

    @llm_completion_callback()
    def stream_complete(
        self, prompt: str, formatted: bool = False, **kwargs: object
    ) -> CompletionResponseGen:
        ASKED.append(prompt)
        text = ""
        for token in ANSWER:
            text += token
            yield CompletionResponse(text=text, delta=token)


@pytest.fixture
def fakellm(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replace the LLM. The list holds every prompt it was given."""
    ASKED.clear()
    monkeypatch.setattr(ragchat, "llm", FakeLLM)
    return ASKED
