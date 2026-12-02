from __future__ import annotations

import argparse
from pathlib import Path

from armand.tts.patch_tera import patch_ruaccent_tokenizer_imports

MODEL_ID = "TeraSpace/TeraTTSv2"


def main() -> None:
    parser = argparse.ArgumentParser(description="Download only the two selected TeraTTSv2 ONNX styles.")
    parser.add_argument("--voices-dir", type=Path, default=Path("voices"))
    args = parser.parse_args()
    target = args.voices_dir / "teratts"
    target.mkdir(parents=True, exist_ok=True)
    from huggingface_hub import HfApi, snapshot_download

    revision = HfApi().model_info(MODEL_ID).sha
    print(f"Downloading {MODEL_ID} at pinned revision {revision}", flush=True)
    snapshot_download(
        repo_id=MODEL_ID,
        repo_type="model",
        revision=revision,
        local_dir=str(target),
        allow_patterns=[
            "teratts.py", "teratts_ruaccent.py", "configuration_teratts.py", "modeling_teratts.py",
            "config.json", "unicode_indexer.json", "models/text_encoder.onnx",
            "models/duration_predictor.onnx", "models/sampler_distilled_cfg3_8step.onnx",
            "models/vocoder.onnx", "ruaccent/dictionary/**", "styles/ru_m5/**", "styles/eng_m4/**",
            "LICENSE", "LICENSE-OPENRAIL", "RUACCENT_NOTICE.txt",
        ],
    )
    # Upstream dictionary mode does not need tokenizers; defer the optional
    # neural-only import so the shipped app can omit Transformers/PyTorch.
    patch_ruaccent_tokenizer_imports(target / "teratts_ruaccent.py")

    required = [
        "teratts.py", "unicode_indexer.json", "models/text_encoder.onnx",
        "models/duration_predictor.onnx", "models/sampler_distilled_cfg3_8step.onnx",
        "models/vocoder.onnx", "ruaccent/dictionary/accents.json.gz",
        "ruaccent/dictionary/omographs.json.gz", "ruaccent/dictionary/yo_words.json.gz",
        "ruaccent/dictionary/yo_homographs.json.gz",
        "styles/ru_m5/style_ttl.npy", "styles/ru_m5/style_dp.npy",
        "styles/eng_m4/style_ttl.npy", "styles/eng_m4/style_dp.npy", "LICENSE",
        "LICENSE-OPENRAIL", "RUACCENT_NOTICE.txt",
    ]
    missing = [name for name in required if not (target / name).is_file()]
    if missing:
        raise RuntimeError(f"TeraTTSv2 incomplete; missing: {', '.join(missing)}")
    size_mb = sum(p.stat().st_size for p in target.rglob("*") if p.is_file()) / (1024 * 1024)
    (target / "ARMAND_PATCH_NOTICE.txt").write_text(
        "Armand modification: the optional Transformers AutoTokenizer imports in "
        "teratts_ruaccent.py were moved into neural-only classes. Armand uses "
        "RUAccent dictionary mode, so this avoids importing Transformers/Tokenizers "
        "and does not change dictionary-mode inference. Upstream license files and "
        "RUAccent notice are retained.\n",
        encoding="utf-8",
    )
    (target / "ARMAND_SOURCE_REVISION.txt").write_text(revision + "\n", encoding="utf-8")
    print(f"TeraTTSv2 installed and verified: {size_mb:.1f} MiB", flush=True)


if __name__ == "__main__":
    main()
