"""Repository-wide invariants for the Alembic revision graph."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory


def test_alembic_revision_graph_has_one_head(monkeypatch) -> None:
    alembic_dir = (
        Path(__file__).resolve().parents[4] / "openrag" / "services" / "persistence" / "migrations" / "alembic"
    )
    monkeypatch.syspath_prepend(str(alembic_dir))
    config = Config(str(alembic_dir / "alembic.ini"))
    config.set_main_option("script_location", str(alembic_dir))

    heads = ScriptDirectory.from_config(config).get_heads()

    # Fork: a7b8c9d0e1f3 merged the partition is_public branch into 2.3.5's head;
    # b8c9d0e1f2a4 merges that into 2.3.8's 335031c96fd2.
    assert heads == ["b8c9d0e1f2a4"]
