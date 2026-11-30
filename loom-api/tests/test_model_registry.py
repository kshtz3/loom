"""Model registry schema: capabilities are stored only when verified; unknown is the default."""
import pytest
from sqlalchemy import delete, inspect, select
from sqlalchemy.exc import IntegrityError

from lib.db import SessionLocal, engine
from lib.timeutil import new_id, utcnow
from models.model_registry import ModelRegistryEntry


@pytest.fixture
def db():
    session = SessionLocal()
    session.execute(delete(ModelRegistryEntry))
    session.commit()
    yield session
    session.rollback()
    session.execute(delete(ModelRegistryEntry))
    session.commit()
    session.close()


def _entry(**values) -> ModelRegistryEntry:
    base = {"id": new_id("mdl"), "provider": "ollama", "identifier": "qwen2.5:7b", "locality": "local"}
    return ModelRegistryEntry(**{**base, **values})


def test_table_exists_after_migration() -> None:
    assert "model_registry" in inspect(engine).get_table_names()


def test_unverified_entry_defaults_every_capability_to_unknown(db) -> None:
    db.add(_entry())
    db.commit()
    row = db.scalar(select(ModelRegistryEntry))
    assert (row.supports_tools, row.supports_structured_output, row.supports_vision) == ("unknown",) * 3
    assert row.context_window is None and row.input_price_per_mtok is None and row.verified_at is None


@pytest.mark.parametrize("values", [{"context_window": 8192}, {"supports_vision": "yes"},
                                    {"supports_tools": "no"}, {"supports_structured_output": "yes"}])
def test_unverified_entry_cannot_store_a_capability(db, values: dict) -> None:
    db.add(_entry(**values))
    with pytest.raises(IntegrityError):
        db.commit()


def test_verified_entry_can_store_capabilities(db) -> None:
    db.add(_entry(context_window=32768, supports_tools="yes", supports_vision="no", verified_at=utcnow()))
    db.commit()
    assert db.scalar(select(ModelRegistryEntry.context_window)) == 32768


@pytest.mark.parametrize("values", [{"locality": "cloud"}, {"supports_vision": "maybe", "verified_at": utcnow()},
                                    {"context_window": 0, "verified_at": utcnow()}])
def test_invalid_values_are_rejected(db, values: dict) -> None:
    db.add(_entry(**values))
    with pytest.raises(IntegrityError):
        db.commit()


def test_provider_and_identifier_are_unique(db) -> None:
    db.add(_entry())
    db.commit()
    db.add(_entry())
    with pytest.raises(IntegrityError):
        db.commit()
