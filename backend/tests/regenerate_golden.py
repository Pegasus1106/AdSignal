"""Regenerate golden expectations after an intentional generator/manifest change.

Run from backend/:  python -m tests.regenerate_golden
Review the diff before committing; golden files exist to catch unintended changes.
"""

import json

from .test_fixtures_golden import GOLDEN, _run, generate, golden_snapshot

if __name__ == "__main__":
    ds = generate()
    GOLDEN.parent.mkdir(exist_ok=True)
    GOLDEN.write_text(json.dumps(golden_snapshot(ds, _run(ds)), indent=2, sort_keys=True) + "\n")
    print(f"wrote {GOLDEN}")
