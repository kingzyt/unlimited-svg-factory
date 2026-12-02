from pathlib import Path

import torch
from safetensors import safe_open
from transformers import AutoConfig, AutoModel

ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = ROOT / "models" / "Unlimited-SVG"
WEIGHT = MODEL_DIR / "model-00001-of-000001.safetensors"
ALLOWED_MISSING = {"model.vision_model.embeddings.position_ids"}


def main():
    config = AutoConfig.from_pretrained(
        MODEL_DIR, trust_remote_code=True, local_files_only=True
    )
    with torch.device("meta"):
        model = AutoModel.from_config(config, trust_remote_code=True)
    expected = model.state_dict()

    with safe_open(WEIGHT, framework="pt", device="cpu") as shard:
        actual = {name: shard.get_slice(name).get_shape() for name in shard.keys()}

    missing = sorted(set(expected) - set(actual))
    unexpected = sorted(set(actual) - set(expected))
    mismatched = sorted(
        name for name in set(expected) & set(actual)
        if tuple(expected[name].shape) != tuple(actual[name])
    )
    parameter_count = sum(parameter.numel() for parameter in model.parameters())

    print(f"missing: {len(missing)} {missing}")
    print(f"unexpected: {len(unexpected)} {unexpected[:20]}")
    print(f"mismatched: {len(mismatched)} {mismatched[:20]}")
    print(f"params: {parameter_count / 1_000_000_000:.3f} B")

    if set(missing) - ALLOWED_MISSING or unexpected or mismatched:
        raise RuntimeError("Model architecture and weight file do not match")
    print("[ok] weight tensors match the model architecture")


if __name__ == "__main__":
    main()
