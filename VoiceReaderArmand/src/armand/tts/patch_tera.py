from __future__ import annotations

import re
from pathlib import Path


def patch_ruaccent_tokenizer_imports(source_file: Path) -> bool:
    """Defer optional Transformers imports; fail closed on unknown upstream code."""
    path = Path(source_file)
    source = path.read_text(encoding="utf-8")
    if re.search(r"(?m)^from transformers import AutoTokenizer\n", source):
        source = re.sub(r"(?m)^from transformers import AutoTokenizer\n", "", source, count=1)
        for class_name in ("_TokenClassifier", "_OmographModel"):
            pattern = rf"(class {class_name}:\n    def __init__\([^\n]+\) -> None:\n)"
            source, replacements = re.subn(
                pattern,
                lambda match: match.group(1) + "        from transformers import AutoTokenizer\n",
                source,
                count=1,
            )
            if replacements != 1:
                raise RuntimeError(f"Could not apply lightweight import patch to {class_name}")
        path.write_text(source, encoding="utf-8")
        return True

    lazy_import_count = source.count("        from transformers import AutoTokenizer\n")
    if lazy_import_count == 2:
        return False
    raise RuntimeError("Unexpected teratts_ruaccent.py import layout; refusing to patch unknown source")
