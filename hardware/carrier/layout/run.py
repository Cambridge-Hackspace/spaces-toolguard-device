"""Run a pcbnew script so that its Python errors are readable.

    python3 layout/run.py layout/place.py [args]

Without this, any exception in a script that holds a loaded board ends in a
segmentation fault with no message: pcbnew's objects crash the interpreter
while it builds the traceback. This prints the error and its line, then
leaves at once."""

import os
import runpy
import sys
import traceback


def hook(kind, value, tb):
    last = traceback.extract_tb(tb)[-1]
    os.write(2, f"{kind.__name__}: {value}\n  at {last.filename}:{last.lineno}: {last.line}\n".encode())
    os._exit(1)


sys.excepthook = hook
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
