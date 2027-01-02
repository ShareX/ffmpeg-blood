"""Use the CLI test reference for Mac benchmarks, including optional custom builds."""
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dropin" / "tools"))
import ffmpeg_reference as ref


def alternate(path):
    try:
        return ref.verify("ffmpeg", path)
    except ValueError as error:
        raise SystemExit(str(error)) from error


if __name__ == "__main__":
    # Zsh scripts historically allowed FF and X265 to name separate builds.
    ff, probe = ref.pair(os.environ.get("FF"))
    print(ff, probe, alternate(os.environ["X265"]) if os.environ.get("X265") else ff, sep="\n")
