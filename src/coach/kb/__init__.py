"""知識包（v1 程式碼包 B；07 規格）：schema、驗證、合併進變化目錄。

    uv run python -m coach.kb validate knowledge/packs/<pack>.yaml
    uv run python -m coach.kb diff     knowledge/packs/<pack>.yaml     # 與 vanilla 比較、列衝突
    uv run python -m coach.kb schema --json                            # 給 LLM 做結構化輸出

程式中：
    from coach.kb import load_catalog_with_knowledge
    cat = load_catalog_with_knowledge()     # catalog/*.yaml ＋ knowledge/packs/*.yaml 合併
"""

from coach.kb.merge import MergeReport, load_catalog_with_knowledge, load_packs, merge_packs
from coach.kb.schema import Pack, load_muscles
from coach.kb.validate import ValidationReport, validate_file, validate_pack

__all__ = ["MergeReport", "Pack", "ValidationReport", "load_catalog_with_knowledge", "load_muscles",
           "load_packs", "merge_packs", "validate_file", "validate_pack"]
