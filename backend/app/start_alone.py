"""Starts a program that goes on when the terminal closes. Used by app/demo.py.

    python -m app.start_alone LOG_FILE PROGRAM [ARGUMENT ...]

An editor or a tool can end a terminal together with every program below it. This small step in
between ends at once, so the program is below nothing, and it also leaves the "job" of the terminal,
which Windows can end as a whole. It prints the process id.
"""

import subprocess
import sys


def main(log_file: str, *command: str) -> int:
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    with open(log_file, "w", encoding="utf-8") as log:

        def start(extra: int) -> int:
            return subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=flags | extra,
            ).pid

        try:
            return start(subprocess.CREATE_BREAKAWAY_FROM_JOB)
        except PermissionError:  # this terminal does not let programs leave its job
            return start(0)


if __name__ == "__main__":
    print(main(*sys.argv[1:]))
