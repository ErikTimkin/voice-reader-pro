from armand.tts.patch_tera import patch_ruaccent_tokenizer_imports


def test_tera_patch_moves_optional_imports_and_is_idempotent(tmp_path):
    source = '''from pathlib import Path
from transformers import AutoTokenizer

class _TokenClassifier:
    def __init__(self, path: Path, device: str) -> None:
        self.tokenizer = AutoTokenizer.from_pretrained(path)

class _OmographModel:
    def __init__(self, path: Path, device: str) -> None:
        self.tokenizer = AutoTokenizer.from_pretrained(path)
'''
    target = tmp_path / "teratts_ruaccent.py"
    target.write_text(source, encoding="utf-8")
    assert patch_ruaccent_tokenizer_imports(target) is True
    patched = target.read_text(encoding="utf-8")
    assert "from transformers" not in patched.split("class _TokenClassifier:")[0]
    assert patched.count("        from transformers import AutoTokenizer") == 2
    assert patch_ruaccent_tokenizer_imports(target) is False
