"""設定ファイル（config/*.yaml）の読み込み。

読み込んだ内容は pydantic で検証するので、YAML の書き間違い
（必須項目の漏れ、存在しないカテゴリの指定など）は起動時にエラーになる。
"""

from __future__ import annotations

from pathlib import Path

import yaml

from research_agent.models import Category, Settings, SourceConfig

# このファイルは src/research_agent/config.py にあるので、2 階層上がプロジェクトのルート
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class ConfigError(Exception):
    """設定ファイルの内容に問題がある場合のエラー。"""


def _read_yaml(path: Path) -> dict:
    if not path.exists():
        raise ConfigError(f"設定ファイルが見つかりません: {path}")
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f)  # safe_load: 任意のコード実行を防ぐ安全な読み込み
    return data or {}


def load_settings(config_dir: Path) -> Settings:
    return Settings.model_validate(_read_yaml(config_dir / "settings.yaml"))


def load_categories(config_dir: Path) -> list[Category]:
    data = _read_yaml(config_dir / "categories.yaml")
    return [Category.model_validate(c) for c in data.get("categories", [])]


def load_sources(config_dir: Path, categories: list[Category]) -> list[SourceConfig]:
    """情報源を読み込み、ID の重複や未定義カテゴリがないかを検証する。"""
    data = _read_yaml(config_dir / "sources.yaml")
    sources = [SourceConfig.model_validate(s) for s in data.get("sources", [])]

    category_ids = {c.id for c in categories}
    seen_ids: set[str] = set()
    for s in sources:
        if s.id in seen_ids:
            raise ConfigError(f"sources.yaml で id が重複しています: {s.id}")
        seen_ids.add(s.id)
        if s.category not in category_ids:
            raise ConfigError(
                f"sources.yaml の {s.id} に未定義のカテゴリ '{s.category}' が指定されています"
            )
    return sources
