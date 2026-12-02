import argparse
import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR_DIR = ROOT / "vendor" / "hf-code"
MODEL_DIR = ROOT / "models" / "Unlimited-SVG"
WEIGHT_NAME = "model-00001-of-000001.safetensors"
WEIGHT_SIZE = 6_672_547_088
WEIGHT_SHA256 = "50b172bc0f6537cb5c941f3fd0e449e0a96758f2dafde79d42799c648f818cdc"
CODE_FILES = (
    "config.json",
    "configuration.json",
    "processor_config.json",
    "configuration_deepseek_v2.py",
    "conversation.py",
    "deepencoder.py",
    "modeling_deepseekv2.py",
    "modeling_unlimitedsvg.py",
    "special_tokens_map.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "model.safetensors.index.json",
    "LICENSE",
)


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(16 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sha256", action="store_true")
    args = parser.parse_args()

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    for name in CODE_FILES:
        source = VENDOR_DIR / name
        if not source.is_file():
            raise RuntimeError(f"Missing vendor file: {source}")
        shutil.copy2(source, MODEL_DIR / name)
    print(f"[ok] synchronized {len(CODE_FILES)} model files")

    weight = MODEL_DIR / WEIGHT_NAME
    if not weight.is_file():
        raise RuntimeError(f"Missing weight: {weight}")
    actual_size = weight.stat().st_size
    marker_path = weight.with_suffix(weight.suffix + ".reheadered.json")
    marker = json.loads(marker_path.read_text(encoding="utf-8")) if marker_path.is_file() else None
    expected_size = marker.get("reheadered_size") if marker else WEIGHT_SIZE
    if expected_size is None:
        raise RuntimeError("Run fix_safetensors_metadata.py once to update the metadata marker")
    if actual_size != expected_size:
        raise RuntimeError(
            f"Invalid weight size: {actual_size}; expected {expected_size}. Resume or repair the file."
        )
    print(f"[ok] weight size: {actual_size}")

    if args.sha256:
        actual_sha256 = sha256(weight)
        if marker is not None:
            if marker.get("original_sha256") != WEIGHT_SHA256:
                raise RuntimeError("The metadata marker does not match the official weight")
            if actual_sha256 != marker.get("reheadered_sha256"):
                raise RuntimeError("The reheadered weight does not match its metadata marker")
            print(f"[ok] reheadered sha256 verified: {actual_sha256}")
        elif actual_sha256 != WEIGHT_SHA256:
            raise RuntimeError(
                f"Invalid weight sha256: {actual_sha256}; expected {WEIGHT_SHA256}"
            )
        else:
            print(f"[ok] sha256 verified: {actual_sha256}")


if __name__ == "__main__":
    main()
