"""Build a reusable StoryMap automation package from a project spec."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tdot_storymap.storymap_factory import build_storymap_package, load_project_spec


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate StoryMap factory handoff files from a JSON project spec.",
    )
    parser.add_argument(
        "--spec",
        default="storymap_projects/smokeywood_gatlinburg.json",
        help="Project spec JSON. Defaults to storymap_projects/smokeywood_gatlinburg.json.",
    )
    parser.add_argument(
        "--output-root",
        default="output/storymap_factory",
        help="Directory where project packages are written.",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    spec_path = _resolve(args.spec)
    output_root = _resolve(args.output_root)
    spec = load_project_spec(spec_path)
    outputs = build_storymap_package(spec, output_root)
    print(f"Built StoryMap factory package for {spec.get('project_id')}:")
    for label, path in outputs.items():
        print(f"  {label}: {path}")
    return 0


def _resolve(path: str) -> Path:
    candidate = Path(path).expanduser()
    if candidate.is_absolute():
        return candidate
    if candidate.exists():
        return candidate.resolve()
    return ROOT / candidate


if __name__ == "__main__":
    raise SystemExit(main())
