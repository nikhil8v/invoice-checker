"""Back up or restore the app's data: the database and the uploaded files.

make backup                                      saves both in storage/backups
make restore FOLDER=storage/backups/<name>       replaces the app's data with a backup, after asking
"""

import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = [sys.executable, str(ROOT / "tools" / "compose.py")]


def run(*arguments: str, send: bytes | None = None) -> bytes:
    """Run a compose command and return what it printed. Stops the script if it fails."""
    result = subprocess.run([*COMPOSE, *arguments], input=send, stdout=subprocess.PIPE)
    if result.returncode:
        sys.exit(f"This step failed: {' '.join(arguments)}")
    return result.stdout


def backup() -> None:
    database = run("exec", "-T", "db", "pg_dump", "-U", "invoice", "--format=custom", "invoice")
    files = run("exec", "-T", "api", "tar", "-cf", "-", "-C", "/app/storage/files", ".")
    if not database.startswith(b"PGDMP") or files[257:262] != b"ustar":
        sys.exit("The backup came out damaged, so nothing was saved.")
    folder = ROOT / "storage" / "backups" / datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    folder.mkdir(parents=True)
    (folder / "database.dump").write_bytes(database)
    (folder / "files.tar").write_bytes(files)
    print(f"Saved {folder.relative_to(ROOT).as_posix()}")


def restore(folder: Path) -> None:
    database, files = (folder / name for name in ("database.dump", "files.tar"))
    if not database.is_file() or not files.is_file():
        sys.exit(f"There is no complete backup in {folder}")
    print("This replaces every order, invoice and audit record in the app with the backup.")
    if input("Type restore to go on: ").strip().lower() != "restore":
        sys.exit("Nothing was changed.")
    run("exec", "-T", "api", "tar", "-xf", "-", "-C", "/app/storage/files", send=files.read_bytes())
    run("stop", "web", "worker", "api")  # so nothing writes while the tables are replaced
    # One transaction: if any part fails, the old data stays.
    run(
        "exec", "-T", "db", "pg_restore", "-U", "invoice", "-d", "invoice", "--clean", "--if-exists",
        "--single-transaction", send=database.read_bytes(),
    )  # fmt: skip
    run("start", "api", "worker", "web")
    print("Restored.")


if __name__ == "__main__":
    if sys.argv[1:] == ["backup"]:
        backup()
    elif len(sys.argv) == 3 and sys.argv[1] == "restore":
        restore(Path(sys.argv[2]))
    else:
        sys.exit(__doc__)
