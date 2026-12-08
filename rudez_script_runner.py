from __future__ import annotations

import builtins
import os
import runpy
import sys
import traceback
from pathlib import Path


class OutputTracker:
    """Pass-through stream wrapper that records whether a script wrote output."""

    def __init__(self, stream):
        self.stream = stream
        self.wrote = False

    def write(self, text):
        if text:
            self.wrote = True
        return self.stream.write(text)

    def flush(self):
        return self.stream.flush()

    def isatty(self):
        return False

    def __getattr__(self, name):
        return getattr(self.stream, name)


def configure_streams() -> tuple[OutputTracker, OutputTracker]:
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(line_buffering=True, write_through=True, encoding="utf-8", errors="replace")
            except TypeError:
                reconfigure(line_buffering=True, write_through=True)
    out = OutputTracker(sys.stdout)
    err = OutputTracker(sys.stderr)
    sys.stdout = out
    sys.stderr = err
    return out, err


def install_gui_input() -> None:
    def gui_input(prompt: object = "") -> str:
        prompt_text = str(prompt)
        if prompt_text:
            sys.stdout.write(prompt_text)
        else:
            sys.stdout.write("[input requested] ")
        sys.stdout.flush()
        line = sys.stdin.readline()
        if line == "":
            raise EOFError("No input received from the GUI console input field.")
        return line.rstrip("\r\n")

    builtins.input = gui_input


def main() -> int:
    if len(sys.argv) < 2:
        sys.stderr.write("Usage: rudez_script_runner.py <script.py> [args...]\n")
        return 2

    script = Path(sys.argv[1]).resolve()
    script_args = sys.argv[2:]
    out, err = configure_streams()
    install_gui_input()

    if not script.exists():
        sys.stderr.write(f"Script not found: {script}\n")
        return 2

    script_dir = str(script.parent)
    if script_dir not in sys.path:
        sys.path.insert(0, script_dir)

    original_argv = sys.argv[:]
    sys.argv = [str(script), *script_args]
    exit_code = 0
    try:
        runpy.run_path(str(script), run_name="__main__")
    except SystemExit as exc:
        code = exc.code
        if code is None:
            exit_code = 0
        elif isinstance(code, int):
            exit_code = code
        else:
            sys.stderr.write(str(code) + "\n")
            exit_code = 1
    except BaseException:
        traceback.print_exc()
        exit_code = 1
    finally:
        sys.argv = original_argv
        sys.stdout.flush()
        sys.stderr.flush()

    if exit_code and not out.wrote and not err.wrote:
        sys.stderr.write(
            "\nRudezSuite script runner diagnostic:\n"
            f"  Script exited with code {exit_code} before writing output.\n"
            f"  Script: {script}\n"
            f"  Working directory: {Path.cwd()}\n"
            f"  Arguments: {script_args}\n"
            "  The script likely called sys.exit(), quit(), or failed during startup before printing.\n"
        )
        sys.stderr.flush()
    return int(exit_code)


if __name__ == "__main__":
    raise SystemExit(main())
