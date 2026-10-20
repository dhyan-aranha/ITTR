from pathlib import Path
import argparse
import sys

from tpbench import BenchmarkResult, show_benchmark

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("files", nargs="*", type=Path,
                    help="one or more benchmark JSON files")
parser.add_argument("--labels", nargs="+",
                    help="one series label per file")
args = parser.parse_args()

if not args.files:
    parser.error("no benchmark file provided")
try:
    result = BenchmarkResult.load_many(args.files, labels=args.labels)
except (OSError, ValueError, KeyError, TypeError) as exc:
    parser.error(str(exc))

show_benchmark(result)
