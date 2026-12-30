"""Delete the app's local data after asking: the database and the uploaded files."""

import subprocess
import sys
from pathlib import Path


def main() -> int:
    print("This deletes every order, invoice, uploaded file and audit record in the app on this computer.")
    print("The sample files in this folder are kept.")
    if input("Type delete to go on: ").strip().lower() != "delete":
        print("Nothing was deleted.")
        return 1
    return subprocess.run([sys.executable, str(Path(__file__).with_name("compose.py")), "down", "-v"]).returncode


if __name__ == "__main__":
    sys.exit(main())
