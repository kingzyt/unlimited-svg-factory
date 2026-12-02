import gc
import os
import re
import tempfile
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parent
MODEL_DIR = ROOT / "models" / "Unlimited-SVG"
TMP_DIR = ROOT / ".tmp"
TMP_DIR.mkdir(exist_ok=True)
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("UNLIMITED_SVG_TMP", str(TMP_DIR))
os.environ.setdefault("TMP", str(TMP_DIR))
os.environ.setdefault("TEMP", str(TMP_DIR))
tempfile.tempdir = str(TMP_DIR)

import torch
from PIL import Image, ImageOps
from safetensors import safe_open
from transformers import AutoModel, AutoTokenizer
from transformers.generation.streamers import BaseStreamer


def flatten_alpha(image):
    if image.mode not in ("RGBA", "LA", "PA") and "transparency" not in image.info:
        return image.convert("RGB")
    rgba = image.convert("RGBA")
    white = Image.new("RGB", rgba.size, (255, 255, 255))
    white.paste(rgba, mask=rgba.getchannel("A"))
    return white


class TokenCounter(BaseStreamer):
    def __init__(self, callback):
        self.callback = callback
        self.count = 0
        self.first = True

    def put(self, value):
        if self.first:
            self.first = False
        else:
            self.count += value.shape[-1]
        self.callback(self.count)

    def end(self):
        self.callback(self.count)


class SVGEngine:
    def __init__(self):
        self.model = None
        self.tokenizer = None
        self.dtype = None

    def unload(self):
        self.model = None
        self.tokenizer = None
        self.dtype = None
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

    def load(self, dtype):
        if dtype not in ("bf16", "int4"):
            raise ValueError("dtype must be bf16 or int4")
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA is unavailable; check PyTorch and the NVIDIA driver")
        if not torch.cuda.is_bf16_supported():
            raise RuntimeError("This GPU does not support BF16 computation")
        if self.dtype == dtype and self.model is not None:
            return 0.0
        self.unload()

        weight = MODEL_DIR / "model-00001-of-000001.safetensors"
        with safe_open(weight, framework="pt", device="cpu") as shard:
            if shard.metadata() is None:
                raise RuntimeError("Run scripts/fix_safetensors_metadata.py before inference")

        started = time.perf_counter()
        self.tokenizer = AutoTokenizer.from_pretrained(
            MODEL_DIR, trust_remote_code=True, local_files_only=True
        )
        options = {
            "trust_remote_code": True,
            "local_files_only": True,
            "use_safetensors": True,
            "low_cpu_mem_usage": True,
            "torch_dtype": torch.bfloat16,
            "attn_implementation": "eager",
        }
        if dtype == "int4":
            from transformers import BitsAndBytesConfig

            options["quantization_config"] = BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_compute_dtype=torch.bfloat16,
                bnb_4bit_quant_type="nf4",
                bnb_4bit_use_double_quant=True,
            )
            options["device_map"] = {"": 0}
        self.model = AutoModel.from_pretrained(MODEL_DIR, **options).eval()
        if dtype == "bf16":
            self.model.cuda()
        self.dtype = dtype
        return time.perf_counter() - started

    def generate(
        self,
        image_path,
        output_dir,
        dtype="bf16",
        resolution=2048,
        max_new_tokens=30000,
        temperature=0.0,
        output_stem="output",
        progress=None,
    ):
        if resolution not in (1024, 2048):
            raise ValueError("resolution must be 1024 or 2048")
        if not 1 <= max_new_tokens <= 30000:
            raise ValueError("max_new_tokens must be between 1 and 30000")
        if not 0 <= temperature <= 1.5:
            raise ValueError("temperature must be between 0 and 1.5")

        def report(stage, tokens=0):
            if progress is not None:
                progress(stage, tokens)

        report("loading")
        load_seconds = self.load(dtype)
        model = self.model
        tokenizer = self.tokenizer
        original_generate = model.generate
        generation = {"tokens": 0}

        def generate_with_options(*args, **kwargs):
            kwargs.pop("temperature", None)
            kwargs.update(
                max_new_tokens=max_new_tokens,
                no_repeat_ngram_size=0,
                repetition_penalty=1,
                do_sample=temperature > 0,
                use_cache=True,
            )
            if temperature > 0:
                kwargs["temperature"] = temperature
            if progress is not None:
                kwargs["streamer"] = TokenCounter(
                    lambda tokens: report("generating", tokens)
                )
            input_ids = kwargs.get("input_ids")
            output = original_generate(*args, **kwargs)
            if input_ids is not None:
                generation["tokens"] = output.shape[1] - input_ids.shape[1]
            return output

        model.generate = generate_with_options
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        raw_path = output_dir / f"{output_stem}.txt"
        svg_path = output_dir / f"{output_stem}.svg"
        torch.cuda.reset_peak_memory_stats()
        started = time.perf_counter()
        try:
            with TemporaryDirectory(dir=TMP_DIR) as directory:
                prepared = Path(directory) / "input.png"
                with Image.open(image_path) as image:
                    ImageOps.pad(
                        flatten_alpha(ImageOps.exif_transpose(image)),
                        (resolution, resolution),
                        method=Image.Resampling.BICUBIC,
                        color=(127, 127, 127),
                    ).save(prepared)
                report("encoding")
                with torch.inference_mode():
                    raw = model.infer(
                        tokenizer,
                        prompt="<image> SVG:",
                        image_file=str(prepared),
                        output_path=directory,
                        base_size=resolution,
                        image_size=resolution,
                        crop_mode=False,
                        eval_mode=True,
                    )
        finally:
            model.generate = original_generate

        torch.cuda.synchronize()
        generation["tokens"] = len(tokenizer.encode(raw, add_special_tokens=False))
        raw_path.write_text(raw, encoding="utf-8")
        match = re.search(r"<svg\b.*?</svg>", raw, re.DOTALL)
        if match is None:
            raise RuntimeError(
                f"Incomplete SVG; increase max tokens. Raw output: {raw_path}"
            )
        svg = match.group()
        ElementTree.fromstring(svg)
        svg_path.write_text(svg, encoding="utf-8")
        elapsed = time.perf_counter() - started
        tokens = generation["tokens"]
        report("complete", tokens)
        return {
            "dtype": dtype,
            "resolution": resolution,
            "max_new_tokens": max_new_tokens,
            "temperature": temperature,
            "tokens": tokens,
            "seconds": round(elapsed, 2),
            "load_seconds": round(load_seconds, 2),
            "tokens_per_second": round(tokens / elapsed, 2),
            "peak_allocated_gib": round(torch.cuda.max_memory_allocated() / 1024**3, 2),
            "peak_reserved_gib": round(torch.cuda.max_memory_reserved() / 1024**3, 2),
        }
