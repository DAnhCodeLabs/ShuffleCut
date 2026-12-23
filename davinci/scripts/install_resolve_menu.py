"""Create the one file Resolve needs to list ShuffleCut under Workspace > Scripts.

Resolve only lists scripts found in its own Scripts folder, so this small pointer is the
single ShuffleCut file outside the project. Run it again after moving the project folder.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[1] / "src"
MENU_FOLDER = Path("Blackmagic Design/DaVinci Resolve/Support/Fusion/Scripts/Utility")

LOADER = '''"""ShuffleCut menu entry. The application itself lives in the project folder below."""

import sys
from pathlib import Path

SOURCE_ROOT = Path({source_root!r})

if not (SOURCE_ROOT / "shufflecut").is_dir():
    from tkinter import Tk, messagebox

    root = Tk()
    root.withdraw()
    messagebox.showerror(
        "ShuffleCut",
        "Không tìm thấy ShuffleCut tại:\\n%s\\n\\n"
        "Nếu bạn đã chuyển thư mục dự án, hãy chạy lại davinci\\\\dev.bat menu." % SOURCE_ROOT,
    )
    root.destroy()
else:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(SOURCE_ROOT))

    from shufflecut.main import run

    resolve_instance = globals().get("resolve")
    if resolve_instance is None and globals().get("bmd") is not None:
        resolve_instance = globals()["bmd"].scriptapp("Resolve")
    run(resolve_instance)
'''


def menu_file() -> Path:
    return Path(os.environ["APPDATA"]) / MENU_FOLDER / "ShuffleCut.py"


def main() -> int:
    target = menu_file()
    if "--remove" in sys.argv:
        target.unlink(missing_ok=True)
        print("[PASS] Da go khoi menu Resolve: %s" % target)
        return 0
    if not target.parent.parent.is_dir():
        print("[ERROR] Khong tim thay thu muc Scripts cua Resolve: %s" % target.parent.parent)
        return 1
    target.parent.mkdir(exist_ok=True)
    target.write_text(LOADER.format(source_root=str(SOURCE_ROOT)), encoding="utf-8")
    print("[PASS] Da tao: %s" % target)
    print("       Trong Resolve: Workspace > Scripts > ShuffleCut")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
