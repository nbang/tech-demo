"""Convert tencent/HunyuanOCR (1.5, the repo root) to an 8-bit MLX build for mlx-vlm 0.8.0.

`mlx_vlm.convert --hf-path tencent/HunyuanOCR` fails on 1.5, which mlx-vlm 0.8.0 predates.
This script works around four gaps, none of which changes the model's maths:

1. config: `vision_config.model_type` is `hunyuan_vl_vision`; mlx-vlm only accepts `hunyuan_vl`.
2. weights: 1.5 ships `lm_head.weight`, which is byte-identical to the tied
   `model.embed_tokens.weight` (the config says `tie_word_embeddings: true`). mlx-vlm has no
   slot for it, so it is dropped.
3. the converter copies the source config.json over the one it writes, losing the
   `quantization` block, so it is put back.
4. 1.5 keeps its chat template in `chat_template.jinja`, which the converter doesn't copy;
   without it the prompt is malformed and the model emits garbage.

Usage (from the project dir):
    .venv/bin/python scripts/convert_hunyuan15.py [--out models/HunyuanOCR-1.5-8bit]
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

QUANT = {"group_size": 64, "bits": 8, "mode": "affine"}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", default="tencent/HunyuanOCR")
    ap.add_argument("--out", default="models/HunyuanOCR-1.5-8bit")
    args = ap.parse_args()

    import mlx.core as mx
    from huggingface_hub import snapshot_download

    # Root files only: v1.0/ (the old model) and dflash/ (a speculative-decoding draft)
    # aren't needed.
    snap = Path(snapshot_download(args.repo, ignore_patterns=["v1.0/*", "dflash/*"]))
    out = Path(args.out)

    with tempfile.TemporaryDirectory(prefix="hunyuan15-src-") as tmp:
        src = Path(tmp)
        for f in snap.iterdir():
            if f.is_file() and f.name not in ("config.json", "model.safetensors"):
                os.symlink(f.resolve(), src / f.name)

        cfg = json.loads((snap / "config.json").read_text())
        cfg["vision_config"]["model_type"] = "hunyuan_vl"  # (1)
        (src / "config.json").write_text(json.dumps(cfg, indent=2))

        weights = mx.load(str((snap / "model.safetensors").resolve()), format="safetensors")
        lm_head = weights.pop("lm_head.weight", None)  # (2)
        if lm_head is not None and not mx.array_equal(lm_head, weights["model.embed_tokens.weight"]).item():
            sys.exit("lm_head differs from embed_tokens; dropping it would change the model")
        mx.save_safetensors(str(src / "model.safetensors"), weights, metadata={"format": "pt"})
        del weights, lm_head

        subprocess.run(
            [sys.executable, "-m", "mlx_vlm", "convert", "--hf-path", str(src),
             "-q", "--q-bits", "8", "--mlx-path", str(out)],
            check=True,
        )

    cfg_path = out / "config.json"
    cfg = json.loads(cfg_path.read_text())
    cfg.setdefault("quantization", QUANT)  # (3)
    cfg.setdefault("quantization_config", QUANT)
    cfg_path.write_text(json.dumps(cfg, indent=2))
    shutil.copy(snap / "chat_template.jinja", out / "chat_template.jinja")  # (4)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
