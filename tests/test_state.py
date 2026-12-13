from datetime import date

import pytest

from research_agent.storage.state import (
    SeenArticlesStore,
    StateFileError,
    prune_run_logs,
    write_json_atomic,
)


def test_save_and_reload(tmp_path):
    path = tmp_path / "seen.json"
    store = SeenArticlesStore(path)
    store.add("abc", "https://example.com/a", "title", date(2026, 12, 13))
    store.save()

    reloaded = SeenArticlesStore(path)
    assert reloaded.contains("abc")
    assert not reloaded.contains("xyz")
    # 一時ファイルが残っていないこと
    assert [p.name for p in tmp_path.iterdir()] == ["seen.json"]


def test_prune_removes_old_entries(tmp_path):
    store = SeenArticlesStore(tmp_path / "seen.json")
    store.add("old", "u1", "oldtitle", date(2026, 1, 1))
    store.add("new", "u2", "newtitle", date(2026, 12, 10))
    removed = store.prune(today=date(2026, 12, 13), retention_days=90)
    assert removed == 1
    assert store.contains("new") and not store.contains("old")
    assert store.contains_title("newtitle") and not store.contains_title("oldtitle")


def test_corrupt_file_raises(tmp_path):
    path = tmp_path / "seen.json"
    path.write_text("{broken", encoding="utf-8")
    with pytest.raises(StateFileError):
        SeenArticlesStore(path)


def test_prune_run_logs(tmp_path):
    for name in ["2026-10-01.json", "2026-12-12.json", "notes.json"]:
        write_json_atomic(tmp_path / name, {})
    removed = prune_run_logs(tmp_path, today=date(2026, 12, 13), retention_days=30)
    assert removed == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == ["2026-12-12.json", "notes.json"]
