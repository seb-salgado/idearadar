"""Turn a labeling page's db collection, exported by the ArtifactData tool, into one labels JSON file.

Export steps (run by Claude, which has the ArtifactData tool):
  1. ArtifactData action="list", url=<labeling page URL>, collection="labels",
     query={"limit": 1000}, out_dir="<scratch dir>"
     → writes one <scratch dir>/labels/<review_id>.json per label (the file name is the doc id).
  2. python -m evals.import_labels <scratch dir>/labels evals/labels/prefilter_user_v1.json
  3. python -m evals.prefilter_report

Works for the Phase 4 `ratings` collection too. Refuses to overwrite an existing file
unless --force, so a frozen export isn't clobbered by accident.

Usage: python -m evals.import_labels <export_dir> <out.json> [--force]
"""
import argparse
import json
from pathlib import Path


def load_export(export_dir: Path) -> dict:
    """{doc_id: document} from a directory of <doc_id>.json files."""
    docs = {p.stem: json.loads(p.read_text()) for p in sorted(Path(export_dir).glob("*.json"))}
    if not docs:
        raise FileNotFoundError(f"No .json documents in {export_dir}")
    return docs


def validate_prefilter_labels(docs: dict) -> None:
    bad = [k for k, v in docs.items() if v.get("label") not in ("yes", "no")]
    if bad:
        raise ValueError(f"{len(bad)} docs have no yes/no label, e.g. {bad[:3]}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("export_dir", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    if args.out.exists() and not args.force:
        raise SystemExit(f"{args.out} exists; pass --force to replace it.")
    docs = load_export(args.export_dir)
    if args.out.name.startswith("prefilter_"):
        validate_prefilter_labels(docs)
    args.out.write_text(json.dumps(docs, indent=1, ensure_ascii=False, sort_keys=True))
    print(f"{len(docs)} labels → {args.out}")
