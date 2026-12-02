import hashlib
import json
import os
import shutil
import struct
import sys
from pathlib import Path

from safetensors import safe_open

EXPECTED_SIZE = 6_672_547_088
EXPECTED_SHA256 = "50b172bc0f6537cb5c941f3fd0e449e0a96758f2dafde79d42799c648f818cdc"


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(16 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect(path):
    with safe_open(path, framework="pt", device="cpu") as shard:
        return shard.metadata(), list(shard.keys())


def write_json_atomic(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def main():
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "").resolve()
    if not path.is_file():
        raise RuntimeError(f"Weight not found: {path}")
    marker_path = path.with_suffix(path.suffix + ".reheadered.json")
    if not marker_path.is_file() and path.stat().st_size != EXPECTED_SIZE:
        raise RuntimeError("The weight size changed; refusing to rewrite an incomplete file")

    metadata, keys = inspect(path)
    if metadata is not None:
        if metadata.get("format") != "pt":
            raise RuntimeError(f"Unexpected safetensors metadata: {metadata}")
        if marker_path.is_file():
            marker = json.loads(marker_path.read_text(encoding="utf-8"))
            actual_sha256 = sha256(path)
            if actual_sha256 != marker.get("reheadered_sha256"):
                raise RuntimeError("The reheadered weight does not match its metadata marker")
            if "reheadered_size" not in marker:
                marker["reheadered_size"] = path.stat().st_size
                write_json_atomic(marker_path, marker)
        print(f"[ok] {path.name} already carries metadata ({len(keys)} tensors)")
        return

    original_sha256 = sha256(path)
    if original_sha256 != EXPECTED_SHA256:
        raise RuntimeError("The weight hash differs from the official release; refusing to modify it")

    with path.open("rb") as source:
        header_size = struct.unpack("<Q", source.read(8))[0]
        header = json.loads(source.read(header_size))
        if "__metadata__" in header:
            raise RuntimeError("Metadata key exists but could not be read")
        header["__metadata__"] = {"format": "pt"}
        encoded_header = json.dumps(header, separators=(",", ":")).encode("utf-8")
        temporary = path.with_suffix(path.suffix + ".reheadered.tmp")
        with temporary.open("wb") as target:
            target.write(struct.pack("<Q", len(encoded_header)))
            target.write(encoded_header)
            shutil.copyfileobj(source, target, length=16 * 1024 * 1024)
            target.flush()
            os.fsync(target.fileno())

    if temporary.stat().st_size != path.stat().st_size + len(encoded_header) - header_size:
        temporary.unlink()
        raise RuntimeError("Reheadered file size is inconsistent")

    metadata, keys = inspect(temporary)
    if metadata != {"format": "pt"} or len(keys) == 0:
        temporary.unlink()
        raise RuntimeError("Could not validate the rewritten safetensors header")
    reheadered_sha256 = sha256(temporary)
    os.replace(temporary, path)
    write_json_atomic(
        marker_path,
        {
            "original_sha256": original_sha256,
            "reheadered_sha256": reheadered_sha256,
            "reheadered_size": path.stat().st_size,
            "tensor_count": len(keys),
        },
    )
    print(f"[ok] {path.name} now carries metadata ({len(keys)} tensors verified)")


if __name__ == "__main__":
    main()
