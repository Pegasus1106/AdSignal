"""Command-line runner: ``python -m adsignal.cli <command>``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import REPO_ROOT, ConfigError, load_all_advertisers

FIXTURE_DIR = REPO_ROOT / "fixtures" / "generated"
REPORT_DIR = REPO_ROOT / "reports" / "generated"


def cmd_validate_config(args: argparse.Namespace) -> int:
    try:
        configs = load_all_advertisers(Path(args.dir) if args.dir else None)
    except ConfigError as exc:
        print(f"INVALID: {exc}", file=sys.stderr)
        return 1
    for c in configs.values():
        print(f"OK  {c.advertiser_id:<20} v{c.config_version}  {c.currency}  prefix={c.transaction_prefix}  "
              f"value={c.measurement.value_definition}  window={c.measurement.delivery_window_hours}h  "
              f"products={len(c.catalog)}")
    return 0


def cmd_generate(args: argparse.Namespace) -> int:
    from .fixtures.generator import DEFAULT_MANIFEST, generate, load_manifest, write

    ds = generate(load_manifest(Path(args.manifest) if args.manifest else DEFAULT_MANIFEST))
    out = write(ds, Path(args.out) if args.out else FIXTURE_DIR)
    n = sum(len(d.orders) for d in ds.by_advertiser.values())
    print(f"Wrote {n} synthetic transactions for {len(ds.by_advertiser)} advertisers to {out}")
    return 0


def cmd_evaluate(args: argparse.Namespace) -> int:
    from .config import advertisers
    from .evaluation import evaluate
    from .fixtures.loader import inputs_from_dir
    from .normalize import parse_ts
    from .reconciliation import reconcile

    root = Path(args.fixtures) if args.fixtures else FIXTURE_DIR
    truth_doc = json.loads((root / "_ground_truth" / "labels.json").read_text())
    as_of = parse_ts(args.as_of or truth_doc["as_of"])
    outputs = []
    for adv in sorted({g["advertiser_id"] for g in truth_doc["labels"]}):
        inp = inputs_from_dir(root, adv)  # detector input: never the ground truth
        outputs.append(reconcile(advertisers()[adv], orders=inp.orders, expectations=inp.expectations,
                                 analytics=inp.analytics, audit=inp.audit, refunds=inp.refunds, as_of=as_of))
    result = evaluate(outputs, truth_doc["labels"])
    result["dataset"] = {"source": "fixture (synthetic)", "seed": truth_doc["seed"], "as_of": as_of.isoformat()}
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = Path(args.out) if args.out else REPORT_DIR / "evaluation.json"
    out_path.write_text(json.dumps(result, indent=2))
    d = result["detection"]
    print(f"Synthetic fixture evaluation (seed {truth_doc['seed']}, {result['sample']['transactions']} transactions)")
    print(f"  micro precision {d['micro_precision']}  micro recall {d['micro_recall']}  "
          f"false positives {d['false_positive_count']}")
    print(f"  reconciliation accuracy (eligible) {result['reconciliation_accuracy_eligible']}")
    for lbl, m in d["per_label"].items():
        print(f"  {lbl:<26} support={m['support']:<4} P={m['precision']}  R={m['recall']}")
    print(f"  runtime ms per advertiser {result['runtime_ms']}")
    print(f"Full report: {out_path}")
    return 0


def cmd_seed(args: argparse.Namespace) -> int:
    from .config import advertisers
    from .db import init_engine, session_scope, sync_advertisers
    from .repository import import_fixtures

    init_engine()
    root = Path(args.fixtures) if args.fixtures else FIXTURE_DIR
    with session_scope() as s:
        sync_advertisers(s, advertisers())
        for adv in advertisers():
            if (root / "ledger" / f"{adv}.json").exists():
                print(adv, import_fixtures(s, root, adv, include_late=args.include_late))
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    from .config import advertisers
    from .db import init_engine, session_scope
    from .repository import parse_as_of, run_validation

    init_engine()
    targets = [args.advertiser] if args.advertiser else list(advertisers())
    with session_scope() as s:
        for adv in targets:
            run, out = run_validation(s, advertisers()[adv], args.source, parse_as_of(args.as_of))
            print(f"run {run.run_id} {adv}: states={out.summary['states']} findings={len(out.findings)}")
    return 0


def cmd_load_ga4(args: argparse.Namespace) -> int:
    from .config import advertisers
    from .db import init_engine, session_scope
    from .normalize import normalize_ga4_row, read_jsonl
    from .repository import load_analytics

    cfg = advertisers()[args.advertiser]
    path = Path(args.file)
    text = path.read_text().lstrip()
    # `bq query --format=json` writes a JSON array; `bq extract` writes newline-delimited JSON.
    rows = json.loads(text) if text.startswith("[") else list(read_jsonl(path))
    events = [e for e in (normalize_ga4_row(r, cfg) for r in rows) if e is not None]
    init_engine()
    with session_scope() as s:
        n = load_analytics(s, cfg.advertiser_id, events, batch_id=args.batch_id)
    print(f"Loaded {n} new GA4 export events (source=ga4_export, batch={args.batch_id}); "
          f"{len(events) - n} already present")
    return 0


def cmd_export_ledger(args: argparse.Namespace) -> int:
    from .db import init_engine, session_scope
    from .repository import export_ledger_snapshot

    init_engine()
    with session_scope() as s:
        n = export_ledger_snapshot(s, args.advertiser, Path(args.out))
    print(f"Wrote {n} ledger rows to {args.out} (load with: bq load --source_format=NEWLINE_DELIMITED_JSON ...)")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="adsignal")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("validate-config", help="validate advertiser YAML configs")
    s.add_argument("--dir")
    s.set_defaults(fn=cmd_validate_config)

    s = sub.add_parser("generate-fixtures", help="write the deterministic synthetic dataset")
    s.add_argument("--manifest")
    s.add_argument("--out")
    s.set_defaults(fn=cmd_generate)

    s = sub.add_parser("evaluate", help="offline detector evaluation against fixture ground truth")
    s.add_argument("--fixtures")
    s.add_argument("--as-of")
    s.add_argument("--out")
    s.set_defaults(fn=cmd_evaluate)

    s = sub.add_parser("seed-fixtures", help="load fixtures into the database (source=fixture)")
    s.add_argument("--fixtures")
    s.add_argument("--include-late", action="store_true", help="also load the delayed analytics batch")
    s.set_defaults(fn=cmd_seed)

    s = sub.add_parser("run-validation", help="reconcile and persist findings")
    s.add_argument("--advertiser")
    s.add_argument("--source", choices=["fixture", "ga4_export"], default="fixture")
    s.add_argument("--as-of", help="ISO timestamp with offset; default now")
    s.set_defaults(fn=cmd_run)

    s = sub.add_parser("load-ga4", help="load GA4 BigQuery export rows (NDJSON) as source=ga4_export")
    s.add_argument("--advertiser", required=True)
    s.add_argument("--file", required=True)
    s.add_argument("--batch-id", required=True)
    s.set_defaults(fn=cmd_load_ga4)

    s = sub.add_parser("export-ledger", help="write an app-ledger snapshot as NDJSON for BigQuery batch load")
    s.add_argument("--advertiser", required=True)
    s.add_argument("--out", required=True)
    s.set_defaults(fn=cmd_export_ledger)

    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
