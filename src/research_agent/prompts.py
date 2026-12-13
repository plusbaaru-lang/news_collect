"""prompts/ フォルダのプロンプトファイルを読み込み、変数を埋め込む。

プロンプトをコードから分離しておくと、資料の品質を改善するときに
Python コードに触れずに文章だけを調整できる。

変数は {{name}} の形で書く（JSON の { } と衝突しないよう二重かっこにしている）。
"""

from __future__ import annotations

import re
from pathlib import Path

_VAR_RE = re.compile(r"\{\{\s*(\w+)\s*\}\}")
_UNTRUSTED_TAG_RE = re.compile(r"</?\s*untrusted_data\s*>", re.IGNORECASE)


class PromptError(Exception):
    pass


def render_prompt(prompts_dir: Path, prompt_name: str, /, **variables: str) -> str:
    # "/" より前の引数は位置引数専用。プロンプト変数に name 等の同名があっても衝突しない
    path = prompts_dir / f"{prompt_name}.md"
    if not path.exists():
        raise PromptError(f"プロンプトファイルが見つかりません: {path}")
    template = path.read_text(encoding="utf-8")

    def replace(match: re.Match) -> str:
        key = match.group(1)
        if key not in variables:
            raise PromptError(f"{path.name} の変数 {{{{{key}}}}} に値が渡されていません")
        return str(variables[key])

    return _VAR_RE.sub(replace, template)


def sanitize_untrusted(text: str) -> str:
    """外部から取得したテキストを <untrusted_data> 内に埋め込む前の無害化。

    データ内に `</untrusted_data>` と書かれていると、そこでデータ領域が終わったと
    AI に誤認させ、後ろの文章を「指示」として読ませる攻撃ができてしまうため、タグを除去する。
    """
    return _UNTRUSTED_TAG_RE.sub("", text)
