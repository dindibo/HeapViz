"""GDB command to launch the heapviz GUI.

Source this file in your .gdbinit:
    source /home/joe/RND/tools/heapviz/heapviz_cmd.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading

# Add heapviz directory to path so we can import our modules
_HEAPVIZ_DIR = os.path.dirname(os.path.abspath(__file__))
if _HEAPVIZ_DIR not in sys.path:
    sys.path.insert(0, _HEAPVIZ_DIR)

import gdb

from models import chunks_to_json

# Track the running GUI process so we don't spawn duplicates
_gui_process: subprocess.Popen | None = None
_refresh_thread: threading.Thread | None = None


def _get_display() -> str | None:
    """Get the DISPLAY environment variable, trying common values."""
    display = os.environ.get("DISPLAY")
    if display:
        return display
    # Try common X11 displays
    for d in (":1", ":0"):
        sock = f"/tmp/.X11-unix/X{d.lstrip(':')}"
        if os.path.exists(sock):
            return d
    return None


def _extract_heap_data() -> str | None:
    """Extract heap data using pwndbg API. Returns JSON string or None."""
    try:
        from parser import parse_heap

        chunks = parse_heap()
        return chunks_to_json(chunks)
    except Exception as e:
        print(f"heapviz: failed to extract heap data: {e}")
        return None


def _refresh_loop(fifo_path: str, data_file: str) -> None:
    """Background thread: waits for refresh requests on FIFO, re-extracts data."""
    while True:
        try:
            with open(fifo_path, "r") as f:
                msg = f.read().strip()
            if msg == "refresh":
                # Must run GDB operations on the main thread
                gdb.post_event(lambda: _do_refresh(data_file))
            elif msg == "quit":
                break
        except OSError:
            break


def _do_refresh(data_file: str) -> None:
    """Re-extract heap data and write to the temp file (runs on GDB main thread)."""
    data = _extract_heap_data()
    if data:
        try:
            with open(data_file, "w") as f:
                f.write(data)
        except OSError as e:
            print(f"heapviz: failed to write refresh data: {e}")


class HeapVizCommand(gdb.Command):
    """Launch an interactive heap visualization GUI.

    Usage: heapviz
    """

    def __init__(self):
        super().__init__("heapviz", gdb.COMMAND_DATA, gdb.COMPLETE_NONE)

    def invoke(self, arg: str, from_tty: bool) -> None:
        global _gui_process, _refresh_thread

        # Check if GUI is already running
        if _gui_process is not None and _gui_process.poll() is None:
            print("heapviz: GUI already running. Close it first or press R to refresh.")
            return

        # Check display
        display = _get_display()
        if not display:
            print("heapviz: no X11 display found. Set DISPLAY or run from a graphical session.")
            return

        # Extract heap data
        data = _extract_heap_data()
        if data is None:
            return

        # Write to temp file
        data_fd, data_file = tempfile.mkstemp(prefix="heapviz_", suffix=".json")
        try:
            os.write(data_fd, data.encode())
        finally:
            os.close(data_fd)

        # Create FIFO for refresh signaling
        fifo_path = data_file + ".fifo"
        try:
            os.mkfifo(fifo_path)
        except OSError as e:
            print(f"heapviz: failed to create FIFO: {e}")
            fifo_path = None

        # Find python3 — use the system python, not GDB's embedded python
        python_bin = "/usr/bin/python3"
        if not os.path.exists(python_bin):
            python_bin = "python3"

        gui_script = os.path.join(_HEAPVIZ_DIR, "gui.py")
        cmd = [python_bin, gui_script, data_file]
        if fifo_path:
            cmd.append(fifo_path)

        # Build a clean environment for the subprocess.
        # pwndbg sets PYTHONHOME/PYTHONPATH to its embedded Python 3.13,
        # which breaks the system python3.  Strip those out.
        env = os.environ.copy()
        env["DISPLAY"] = display
        for key in ("PYTHONHOME", "PYTHONPATH", "PYTHONNOUSERSITE"):
            env.pop(key, None)

        try:
            _gui_process = subprocess.Popen(
                cmd,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
        except OSError as e:
            print(f"heapviz: failed to launch GUI: {e}")
            return

        # Give the process a moment to start (or crash)
        import time
        time.sleep(0.3)
        retcode = _gui_process.poll()
        if retcode is not None:
            stderr = _gui_process.stderr.read().decode(errors="replace").strip()
            print(f"heapviz: GUI process exited immediately (code {retcode})")
            if stderr:
                for line in stderr.splitlines()[-10:]:
                    print(f"  {line}")
            return

        print(f"heapviz: GUI launched (pid {_gui_process.pid}). Press R in the GUI to refresh.")

        # Start refresh listener thread
        if fifo_path:
            _refresh_thread = threading.Thread(
                target=_refresh_loop,
                args=(fifo_path, data_file),
                daemon=True,
            )
            _refresh_thread.start()

        # Cleanup thread — also reports errors if GUI crashes later
        def _wait_and_cleanup():
            proc = _gui_process
            if proc:
                proc.wait()
                if proc.returncode != 0:
                    stderr = proc.stderr.read().decode(errors="replace").strip()
                    if stderr:
                        def _report():
                            print(f"heapviz: GUI exited with code {proc.returncode}")
                            for line in stderr.splitlines()[-5:]:
                                print(f"  {line}")
                        gdb.post_event(_report)
            # Cleanup temp files
            for path in (data_file, fifo_path):
                if path:
                    try:
                        os.unlink(path)
                    except OSError:
                        pass

        threading.Thread(target=_wait_and_cleanup, daemon=True).start()


HeapVizCommand()
print("heapviz: command registered. Use 'heapviz' to launch the heap visualization GUI.")
