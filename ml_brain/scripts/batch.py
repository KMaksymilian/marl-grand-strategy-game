"""CLI and script-level imports for settlement training."""
from ..training.batch import (
    Plan, checkpoint, derive, digest, encoder_for, environment, episode, main,
    metrics_digest, read, replay, run, setup,
)

if __name__ == "__main__":
    import sys
    if sys.argv[1:2] == ["marl"]:
        from ml_brain.training.shared_marl import main as marl_main
        marl_main(sys.argv[2:])
    else:
        main()
