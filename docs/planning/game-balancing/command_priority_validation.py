"""Run the command-priority holdout with the continuity study's paired metrics."""

from unittest.mock import patch

from . import continuity_validation


def main():
    with patch.multiple(continuity_validation, SEED_RANGE=range(34000, 35000), AUTHORED_SEEDS=(35001, 35007)):
        continuity_validation.main()


if __name__ == "__main__":
    main()
