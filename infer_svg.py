import argparse
from pathlib import Path

from svg_engine import ROOT, SVGEngine

PRESETS = {
    "fast": {"resolution": 1024, "max_new_tokens": 4000},
    "balanced": {"resolution": 2048, "max_new_tokens": 12000},
    "quality": {"resolution": 2048, "max_new_tokens": 30000},
}


def parse_args():
    parser = argparse.ArgumentParser(description="Convert an image to SVG locally")
    parser.add_argument("image", type=Path)
    parser.add_argument("--preset", choices=PRESETS, default="quality")
    parser.add_argument("--dtype", choices=("bf16", "int4"), default="bf16")
    parser.add_argument("--resolution", type=int, choices=(1024, 2048))
    parser.add_argument("--max-new-tokens", type=int)
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    preset = PRESETS[args.preset]
    args.resolution = args.resolution or preset["resolution"]
    args.max_new_tokens = args.max_new_tokens or preset["max_new_tokens"]
    if args.max_new_tokens < 1 or args.temperature < 0:
        parser.error("max-new-tokens must be positive and temperature cannot be negative")
    if not args.image.is_file():
        parser.error(f"Image not found: {args.image}")
    args.output = args.output or ROOT / "outputs" / f"{args.image.stem}.svg"
    if not args.output.is_absolute():
        args.output = (Path.cwd() / args.output).resolve()
    args.raw_output = args.output.with_suffix(".txt")
    for output in (args.output, args.raw_output):
        if output.exists() and not args.overwrite:
            parser.error(f"Output exists (use --overwrite): {output}")
    return args


def main():
    args = parse_args()
    print(f"Loading {args.dtype} model and generating at {args.resolution}px...", flush=True)
    result = SVGEngine().generate(
        args.image,
        args.output.parent,
        dtype=args.dtype,
        resolution=args.resolution,
        max_new_tokens=args.max_new_tokens,
        temperature=args.temperature,
        output_stem=args.output.stem,
    )
    print(f"[ok] SVG: {args.output}")
    print(f"[ok] raw output: {args.raw_output}")
    print(
        f"tokens={result['tokens']} time={result['seconds']:.1f}s "
        f"speed={result['tokens_per_second']:.1f} tok/s "
        f"peak_allocated={result['peak_allocated_gib']:.2f}GiB "
        f"peak_reserved={result['peak_reserved_gib']:.2f}GiB"
    )


if __name__ == "__main__":
    main()
