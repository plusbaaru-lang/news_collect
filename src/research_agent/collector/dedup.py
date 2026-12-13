"""重複記事の排除。

2 段階で判定する:
1. 既読チェック: 過去の実行で記録済みの記事 ID、または同じタイトル（正規化後の完全一致）を除外する
2. 類似タイトルチェック: 今回の候補の中で、ほぼ同じタイトルの記事を 1 件にまとめる
   （例: 同じ発表が複数のフィードに掲載されている場合）

過去分との比較を「完全一致」に留めているのは、数千件の過去タイトルと
あいまい比較すると処理が重くなるため。日をまたいだ同一話題の判定は、
Phase 2 で AI が過去テーマ履歴を見て行う。
"""

from __future__ import annotations

from difflib import SequenceMatcher
from typing import Callable, Iterable

from research_agent.collector.normalize import normalize_title
from research_agent.models import Article

# 同じ話題が重複した場合、公式情報を優先して残す
_RELIABILITY_RANK = {"official": 0, "media": 1}


def _is_similar(a: str, b: str, threshold: float) -> bool:
    if a == b:
        return True
    matcher = SequenceMatcher(None, a, b)
    # quick_ratio は ratio の上限値を高速に求める。足切りに使って計算量を減らす
    return matcher.quick_ratio() >= threshold and matcher.ratio() >= threshold


def deduplicate(
    articles: Iterable[Article],
    is_seen: Callable[[str], bool],
    title_similarity_threshold: float,
    is_seen_title: Callable[[str], bool] = lambda _: False,
) -> list[Article]:
    """既読記事と、類似タイトルの重複を取り除いた記事リストを返す。

    is_seen:       記事 ID が既読かどうかを返す関数
    is_seen_title: 正規化タイトルが既読かどうかを返す関数
    """
    # 公式情報 → 公開日が新しい順、で並べておくと、重複時に「先に来た方」を残せばよい
    ordered = sorted(
        articles,
        key=lambda a: (
            _RELIABILITY_RANK.get(a.reliability, 9),
            -(a.published.timestamp() if a.published else 0),
        ),
    )

    kept: list[Article] = []
    kept_ids: set[str] = set()
    kept_titles: list[str] = []
    for article in ordered:
        if is_seen(article.id) or article.id in kept_ids:
            continue
        title = normalize_title(article.title)
        if title and is_seen_title(title):
            continue
        if title and any(
            _is_similar(title, t, title_similarity_threshold) for t in kept_titles
        ):
            continue
        kept.append(article)
        kept_ids.add(article.id)
        kept_titles.append(title)
    return kept
