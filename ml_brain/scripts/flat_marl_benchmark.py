"""Run the preregistered validation, lock one checkpoint, then open its test suite."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import time

from ml_brain.scripts.flat_marl_eval import PROTOCOL, read


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("training", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--wait", action="store_true", help="wait for the producer to publish complete checkpoint directories")
    args = parser.parse_args()
    protocol = read(PROTOCOL)
    def run(job):
        subprocess.run([sys.executable, "-m", "ml_brain.scripts.flat_marl_eval",
                        job[0], args.output, *job[1:]], check=True)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(run, [("reference", "--variant", v) for v in protocol["validation"]]))
        for n in protocol["candidate_episodes"]:
            checkpoint = args.training / f"cp-{n}" / "model.json"
            while args.wait and not checkpoint.exists():
                time.sleep(5)
            if not checkpoint.is_file():
                raise FileNotFoundError(checkpoint)
            list(pool.map(run, [("candidate", "--variant", v, "--episode", str(n),
                                 "--checkpoint", str(checkpoint)) for v in protocol["validation"]]))
        run(("select", "--initial", str(args.training / "cp-0" / "model.json")))
        list(pool.map(run, [("test", "--variant", v, "--arm", arm)
                           for arm in protocol["test_arms"] for v in protocol["test"]]))
    run(("summarize",))


if __name__ == "__main__":
    main()
