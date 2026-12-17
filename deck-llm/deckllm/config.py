from __future__ import annotations

import os
from pathlib import Path

import yaml


def load_config(path: str | Path = "config.yaml") -> dict:
    path = Path(path).resolve()
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    base = path.parent

    def resolve(p):
        return str((base / p).resolve()) if p and not Path(p).is_absolute() else p

    for key in ("semantic_layer", "template", "output_dir", "runs_dir"):
        cfg[key] = resolve(cfg.get(key))

    wh = cfg["warehouse"]
    if wh.get("url_env") and os.environ.get(wh["url_env"]):
        wh["url"] = os.environ[wh["url_env"]]
    elif wh["url"].startswith("sqlite:///") and not wh["url"].startswith("sqlite:////"):
        # relative sqlite paths are relative to the config file
        wh["url"] = "sqlite:///" + resolve(wh["url"][len("sqlite:///"):])
    return cfg
