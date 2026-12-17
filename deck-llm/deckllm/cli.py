"""python -m deckllm {generate,render,check,sample-db} ..."""

from __future__ import annotations

import argparse
import contextlib
import os
import sys
from pathlib import Path

from .config import load_config


def _backend(cfg: dict, name: str):
    """-> (llm or None, context manager that keeps the server up while we work)."""
    if name == "mock":
        return None, contextlib.nullcontext()
    from .llm import ChatLLM
    from .server import OnDemandServer

    bcfg = cfg["backends"][name]
    llm = ChatLLM.from_config(bcfg)
    key = os.environ.get(bcfg["api_key_env"]) if bcfg.get("api_key_env") else None
    return llm, OnDemandServer(bcfg, key)


def cmd_generate(args, cfg):
    from .pipeline import Pipeline

    llm, server = _backend(cfg, args.backend or cfg.get("backend", "local"))
    with server:
        run = Pipeline(cfg, llm).generate(args.request, args.audience, args.out)
    print(f"\nDeck:    {run.pptx_path}\nRun log: {run.run_path}")
    if run.issues:
        print(f"\nNEEDS REVIEW - {len(run.issues)} issue(s):")
        for i in run.issues:
            print(f"  - {i}")
        return 2
    return 0


def cmd_render(args, cfg):
    from .pipeline import rerender

    path, warnings = rerender(cfg, args.run, args.out)
    print(f"Deck: {path}")
    for w in warnings:
        print(f"  ! {w}")
    return 2 if warnings else 0


def cmd_check(args, cfg):
    """Does the semantic layer match the warehouse, and is the model reachable?"""
    from .semantic import SemanticLayer
    from .server import is_ready
    from .warehouse import Warehouse

    ok = True
    sem = SemanticLayer.load(cfg["semantic_layer"])
    schema = Warehouse(cfg["warehouse"]["url"], cfg["warehouse"].get("dialect")).schema()
    print(f"warehouse: {len(schema)} tables")
    for t in sem.tables:
        if t["name"] not in schema:
            print(f"  ✗ table {t['name']} is in the semantic layer but not the warehouse"); ok = False
            continue
        for col in t.get("columns") or {}:
            if col not in schema[t["name"]]:
                print(f"  ✗ {t['name']}.{col} not in warehouse"); ok = False
    undocumented = sorted(set(schema) - {t["name"] for t in sem.tables})
    if undocumented:
        print(f"  ! tables not in the semantic layer (the model will not know them): {undocumented}")
    for name, b in cfg.get("backends", {}).items():
        key = os.environ.get(b["api_key_env"]) if b.get("api_key_env") else None
        print(f"backend {name}: {'up' if is_ready(b['base_url'], key) else 'down'} ({b['base_url']}, {b['model']})")
    print("semantic layer OK" if ok else "semantic layer has errors")
    return 0 if ok else 1


def cmd_sample_db(args, cfg):
    from .sample_data import build

    url = cfg["warehouse"]["url"]
    if not url.startswith("sqlite:///"):
        print("sample-db only writes SQLite; warehouse.url points elsewhere"); return 1
    path = build(Path(url[len("sqlite:///"):]))
    print(f"sample warehouse written to {path} (invented data)")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="deckllm", description="Warehouse data -> presentation deck")
    p.add_argument("--config", default="config.yaml")
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate", help="build a deck from a request")
    g.add_argument("request")
    g.add_argument("--audience", default="exec")
    g.add_argument("--backend", choices=["local", "remote", "mock"])
    g.add_argument("--out")
    g.set_defaults(fn=cmd_generate)

    r = sub.add_parser("render", help="re-render a (hand-edited) run log")
    r.add_argument("run")
    r.add_argument("--out")
    r.set_defaults(fn=cmd_render)

    sub.add_parser("check", help="validate semantic layer vs warehouse, ping backends").set_defaults(fn=cmd_check)
    sub.add_parser("sample-db", help="create the sample SQLite warehouse").set_defaults(fn=cmd_sample_db)

    args = p.parse_args(argv)
    return args.fn(args, load_config(args.config))


if __name__ == "__main__":
    sys.exit(main())
