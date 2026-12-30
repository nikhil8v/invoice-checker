"""Run a compose command with Docker or, if Docker isn't installed, Podman."""

import shutil
import subprocess
import sys


def main() -> int:
    engine = next((name for name in ("docker", "podman") if shutil.which(name)), None)
    if not engine:
        print("Install Docker Desktop, or Podman with podman-compose, and start it.")
        return 1
    return subprocess.run([engine, "compose", *sys.argv[1:]]).returncode


if __name__ == "__main__":
    sys.exit(main())
