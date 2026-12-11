import sys
from pathlib import Path


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--portable-check":
        from videoguide.portable_check import run_check

        run_check(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        from videoguide.ui import main

        main()
