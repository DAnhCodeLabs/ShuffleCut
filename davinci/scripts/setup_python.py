"""Create the private runtime in davinci/python from the Python that runs this script.

Run it with the machine's Python: `py -3.14 scripts/setup_python.py`. Nothing is installed
outside the project folder.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

TARGET = Path(__file__).resolve().parents[1] / "python"
SKIPPED = {"Doc", "Scripts", "include", "libs", "site-packages", "test", "idlelib", "turtledemo", "__pycache__"}
SEARCH_PATH = ("Lib", r"Lib\site-packages", "DLLs", ".", r"..\src", "..")
TOOLS = ("ruff==0.17.0", "mypy==2.4.0")


def main() -> int:
    source = Path(sys.base_prefix)
    executable = TARGET / "python.exe"
    if executable.exists():
        print("[PASS] Da co Python rieng: %s" % executable)
        return 0
    if sys.version_info[:2] != (3, 14) or not (source / "python.exe").exists():
        print("[ERROR] Can chay bang Python 3.14 cai tu python.org.")
        return 1
    print("[INFO] Dang chep Python tu %s" % source)
    shutil.copytree(source, TARGET, ignore=lambda _path, names: SKIPPED.intersection(names))
    (TARGET / "Lib" / "site-packages").mkdir()
    # The ._pth file isolates this runtime from the registry, PYTHONPATH and user packages.
    (TARGET / "python314._pth").write_text("\n".join(SEARCH_PATH) + "\n", encoding="ascii")
    pip = [str(executable), "-m", "pip", "install", "--no-cache-dir", "--no-warn-script-location"]
    subprocess.run([str(executable), "-m", "ensurepip"], check=True, stdout=subprocess.DEVNULL)
    subprocess.run([*pip, "--quiet", "--disable-pip-version-check", *TOOLS], check=True)
    print("[PASS] Da tao Python rieng: %s" % executable)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
