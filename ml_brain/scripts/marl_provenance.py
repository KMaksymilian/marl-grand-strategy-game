"""Archive the exact local source overlay and inventory a finished flat-MARL run."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import platform
import subprocess
from zipfile import ZipFile, ZIP_DEFLATED

import torch


def git(*args):
    return subprocess.check_output(["git", *args])


def fingerprint(path):
    with path.open("rb") as stream:
        digest = sha256()
        while block := stream.read(1024 * 1024):
            digest.update(block)
    return dict(bytes=path.stat().st_size, sha256=digest.hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("artifacts", nargs="+", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("choose a new output directory")
    changed = git("diff", "--name-only", "-z", "HEAD").split(b"\0")
    untracked = git("ls-files", "--others", "--exclude-standard", "-z").split(b"\0")
    relative = sorted({Path(name.decode("utf8")) for name in changed + untracked if name})
    files = set()
    for path in args.artifacts:
        if path.is_file():
            files.add(path)
        elif path.is_dir():
            files.update(p for p in path.rglob("*") if p.is_file())
        else:
            parser.error(f"artifact missing: {path}")
    args.output.mkdir(parents=True)
    archive = args.output / "source-overlay.zip"
    deleted = []
    with ZipFile(archive, "w", ZIP_DEFLATED) as out:
        for path in relative:
            if path.is_file():
                out.write(path, path.as_posix())
            else:
                deleted.append(path.as_posix())
    metadata = dict(
        revision=git("rev-parse", "HEAD").decode().strip(),
        branch=git("branch", "--show-current").decode().strip(),
        source_overlay=fingerprint(archive), removed_paths=deleted,
        changed_sources={p.as_posix(): fingerprint(p) for p in relative if p.is_file()},
        artifacts={p.as_posix(): fingerprint(p) for p in sorted(files)},
        python=platform.python_version(), platform=platform.platform(), torch=torch.__version__,
        cuda=torch.version.cuda, gpu=torch.cuda.get_device_name(0))
    (args.output / "manifest.json").write_text(json.dumps(metadata, indent=2), encoding="utf8")
    # Keep one portable baseline including the otherwise Git-ignored weights and logs.
    with ZipFile(args.output / "flat-marl-benchmark.zip", "w", ZIP_DEFLATED, compresslevel=3) as bundle:
        bundle.write(archive, archive.name)
        bundle.write(args.output / "manifest.json", "manifest.json")
        for path in sorted(files):
            bundle.write(path, path.relative_to(Path.cwd()) if path.is_absolute() else path)


if __name__ == "__main__":
    main()
