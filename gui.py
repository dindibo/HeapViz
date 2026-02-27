#!/usr/bin/env python3
"""Standalone Tkinter GUI for heap visualization.

Usage:
    python3 gui.py <json_file> [refresh_fifo]
    python3 gui.py --demo
"""

from __future__ import annotations

import json
import math
import os
import sys
import tkinter as tk
from tkinter import simpledialog
from typing import List, Optional, Tuple

# Allow importing models from same directory
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from models import HeapChunk, chunks_from_json


# -- Colors --
BG_COLOR = "#1a1a2e"
BORDER_COLOR = "#333355"
COLOR_INUSE = "#cc4444"
COLOR_FREE = "#555566"
COLOR_TOP = "#44aa44"
COLOR_HIGHLIGHT = "#4488ff"
LABEL_COLOR = "#dddddd"
TOOLTIP_BG = "#2a2a3e"
TOOLTIP_FG = "#eeeeee"

CHUNK_HEIGHT = 38
ROW_PAD = 6
MIN_CHUNK_WIDTH = 40
LABEL_FONT = ("Monospace", 8)
TITLE_FONT = ("Monospace", 11, "bold")

BLINK_INTERVAL_MS = 500


def _chunk_color(chunk: HeapChunk) -> str:
    if chunk.is_top:
        return COLOR_TOP
    if chunk.in_use:
        return COLOR_INUSE
    return COLOR_FREE


def _status_text(chunk: HeapChunk) -> str:
    if chunk.is_top:
        return "top"
    return "in-use" if chunk.in_use else "freed"


def _flags_text(chunk: HeapChunk) -> str:
    parts = []
    if chunk.prev_inuse:
        parts.append("P")
    if chunk.is_mmapped:
        parts.append("M")
    if chunk.non_main_arena:
        parts.append("N")
    return "|".join(parts) if parts else "-"


class Tooltip:
    """Hover tooltip for canvas items."""

    def __init__(self, canvas: tk.Canvas):
        self.canvas = canvas
        self.tip_window: Optional[tk.Toplevel] = None

    def show(self, text: str, x: int, y: int) -> None:
        self.hide()
        tw = tk.Toplevel(self.canvas)
        tw.wm_overrideredirect(True)
        # Position near cursor
        tw.wm_geometry(f"+{x + 15}+{y + 10}")
        label = tk.Label(
            tw,
            text=text,
            justify=tk.LEFT,
            background=TOOLTIP_BG,
            foreground=TOOLTIP_FG,
            relief=tk.SOLID,
            borderwidth=1,
            font=("Monospace", 9),
            padx=6,
            pady=4,
        )
        label.pack()
        self.tip_window = tw

    def hide(self) -> None:
        if self.tip_window:
            self.tip_window.destroy()
            self.tip_window = None


class HeapVizApp:
    def __init__(self, root: tk.Tk, chunks: List[HeapChunk], data_file: str | None = None,
                 refresh_fifo: str | None = None):
        self.root = root
        self.chunks = chunks
        self.data_file = data_file
        self.refresh_fifo = refresh_fifo
        self.highlight_index: Optional[int] = None
        self.blink_on = True
        self.blink_after_id: Optional[str] = None

        # chunk_index -> (rect_id, label_id)
        self.chunk_items: dict[int, Tuple[int, int]] = {}

        self.root.title("heapviz")
        self.root.configure(bg=BG_COLOR)
        self.root.minsize(800, 400)

        # Title bar
        title_frame = tk.Frame(root, bg=BG_COLOR)
        title_frame.pack(fill=tk.X, padx=8, pady=(8, 0))
        tk.Label(
            title_frame,
            text="heapviz",
            font=TITLE_FONT,
            fg=LABEL_COLOR,
            bg=BG_COLOR,
        ).pack(side=tk.LEFT)
        self.status_label = tk.Label(
            title_frame,
            text="",
            font=LABEL_FONT,
            fg="#888888",
            bg=BG_COLOR,
        )
        self.status_label.pack(side=tk.RIGHT)

        # Help bar
        help_frame = tk.Frame(root, bg="#222244")
        help_frame.pack(fill=tk.X, padx=8, pady=(4, 0))
        tk.Label(
            help_frame,
            text="  G: goto chunk   R: refresh   Q: quit  ",
            font=LABEL_FONT,
            fg="#999999",
            bg="#222244",
        ).pack(side=tk.LEFT, padx=4, pady=2)
        # Legend
        legend_frame = tk.Frame(help_frame, bg="#222244")
        legend_frame.pack(side=tk.RIGHT, padx=4, pady=2)
        for label, color in [("in-use", COLOR_INUSE), ("freed", COLOR_FREE), ("top", COLOR_TOP)]:
            tk.Label(legend_frame, text="\u2588", fg=color, bg="#222244",
                     font=("Monospace", 10)).pack(side=tk.LEFT)
            tk.Label(legend_frame, text=label + "  ", fg="#999999", bg="#222244",
                     font=LABEL_FONT).pack(side=tk.LEFT)

        # Canvas with scrollbar
        canvas_frame = tk.Frame(root, bg=BG_COLOR)
        canvas_frame.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        self.scrollbar = tk.Scrollbar(canvas_frame, orient=tk.VERTICAL)
        self.scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        self.canvas = tk.Canvas(
            canvas_frame,
            bg=BG_COLOR,
            highlightthickness=0,
            yscrollcommand=self.scrollbar.set,
        )
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.scrollbar.config(command=self.canvas.yview)

        self.tooltip = Tooltip(self.canvas)

        # Bindings
        self.root.bind("<Key-q>", lambda e: self.quit())
        self.root.bind("<Key-Q>", lambda e: self.quit())
        self.root.bind("<Key-g>", lambda e: self.goto_chunk())
        self.root.bind("<Key-G>", lambda e: self.goto_chunk())
        self.root.bind("<Key-r>", lambda e: self.refresh())
        self.root.bind("<Key-R>", lambda e: self.refresh())
        self.canvas.bind("<Configure>", lambda e: self.render())
        self.canvas.bind("<Motion>", self.on_motion)
        self.canvas.bind("<Leave>", lambda e: self.tooltip.hide())
        # Mousewheel scrolling
        self.canvas.bind("<Button-4>", lambda e: self.canvas.yview_scroll(-3, "units"))
        self.canvas.bind("<Button-5>", lambda e: self.canvas.yview_scroll(3, "units"))
        self.canvas.bind("<MouseWheel>", self._on_mousewheel)

        self._update_status()
        self.root.after(100, self.render)

    def _on_mousewheel(self, event: tk.Event) -> None:
        self.canvas.yview_scroll(-1 * (event.delta // 120), "units")

    def _update_status(self) -> None:
        n = len(self.chunks)
        total_size = sum(c.real_size for c in self.chunks)
        in_use = sum(1 for c in self.chunks if c.in_use)
        freed = sum(1 for c in self.chunks if not c.in_use and not c.is_top)
        if self.chunks:
            lo = hex(self.chunks[0].address)
            hi = hex(self.chunks[-1].address)
        else:
            lo = hi = "N/A"
        self.status_label.config(
            text=f"{n} chunks | {in_use} in-use, {freed} freed | "
                 f"total {total_size:#x} bytes | {lo} .. {hi}"
        )

    def render(self) -> None:
        self.canvas.delete("all")
        self.chunk_items.clear()

        if not self.chunks:
            self.canvas.create_text(
                self.canvas.winfo_width() // 2,
                self.canvas.winfo_height() // 2,
                text="No chunks to display",
                fill=LABEL_COLOR,
                font=TITLE_FONT,
            )
            return

        canvas_width = self.canvas.winfo_width()
        if canvas_width < 50:
            canvas_width = 800

        # Compute proportional widths using log scale
        sizes = [c.real_size if c.real_size > 0 else 1 for c in self.chunks]
        log_sizes = [math.log2(max(s, 1)) + 1 for s in sizes]
        max_log = max(log_sizes) if log_sizes else 1

        # Scale so the largest chunk fills about 40% of canvas width
        usable_width = canvas_width - 20  # margins
        scale = (usable_width * 0.4) / max_log if max_log > 0 else 1

        # Flow layout: pack chunks left-to-right, wrap to next row
        x = 10
        y = 10
        row_height = CHUNK_HEIGHT + ROW_PAD

        for i, chunk in enumerate(self.chunks):
            w = max(int(log_sizes[i] * scale), MIN_CHUNK_WIDTH)

            # Wrap to next row if this chunk doesn't fit
            if x + w > canvas_width - 10 and x > 10:
                x = 10
                y += row_height

            color = _chunk_color(chunk)
            if self.highlight_index == i and self.blink_on:
                color = COLOR_HIGHLIGHT

            rect_id = self.canvas.create_rectangle(
                x, y, x + w, y + CHUNK_HEIGHT,
                fill=color,
                outline=BORDER_COLOR,
                width=1,
            )

            # Address label inside chunk
            label_text = f"{chunk.address:#x}"
            # Only show if chunk is wide enough
            if w >= 80:
                label_text += f"\n{chunk.real_size:#x}"
            label_id = self.canvas.create_text(
                x + w // 2,
                y + CHUNK_HEIGHT // 2,
                text=label_text,
                fill=LABEL_COLOR,
                font=LABEL_FONT,
                anchor=tk.CENTER,
            )

            self.chunk_items[i] = (rect_id, label_id)
            x += w + 2

        # Update scroll region
        total_height = y + row_height + 20
        self.canvas.config(scrollregion=(0, 0, canvas_width, total_height))

        # Restart blink timer
        self._restart_blink()

    def _restart_blink(self) -> None:
        if self.blink_after_id:
            self.root.after_cancel(self.blink_after_id)
            self.blink_after_id = None
        if self.highlight_index is not None:
            self._blink_tick()

    def _blink_tick(self) -> None:
        if self.highlight_index is None:
            return
        self.blink_on = not self.blink_on
        idx = self.highlight_index
        if idx in self.chunk_items:
            rect_id, _ = self.chunk_items[idx]
            if self.blink_on:
                self.canvas.itemconfig(rect_id, fill=COLOR_HIGHLIGHT)
            else:
                self.canvas.itemconfig(rect_id, fill=_chunk_color(self.chunks[idx]))
        self.blink_after_id = self.root.after(BLINK_INTERVAL_MS, self._blink_tick)

    def on_motion(self, event: tk.Event) -> None:
        item = self.canvas.find_closest(event.x, self.canvas.canvasy(event.y))
        if not item:
            self.tooltip.hide()
            return

        # Find which chunk this item belongs to
        item_id = item[0]
        chunk_idx = None
        for idx, (rid, lid) in self.chunk_items.items():
            if item_id in (rid, lid):
                chunk_idx = idx
                break

        if chunk_idx is None:
            self.tooltip.hide()
            return

        chunk = self.chunks[chunk_idx]
        tip = (
            f"Chunk #{chunk_idx}\n"
            f"Address: {chunk.address:#x}\n"
            f"Size:    {chunk.real_size:#x} ({chunk.real_size})\n"
            f"Raw:     {chunk.size:#x}\n"
            f"Status:  {_status_text(chunk)}\n"
            f"Flags:   {_flags_text(chunk)}"
        )
        # Use absolute screen coordinates for tooltip
        abs_x = self.root.winfo_rootx() + event.x
        abs_y = self.root.winfo_rooty() + event.y
        self.tooltip.show(tip, abs_x, abs_y)

    def goto_chunk(self) -> None:
        self.tooltip.hide()
        answer = simpledialog.askstring(
            "Go to chunk",
            "Enter chunk index (decimal) or address (hex, e.g. 0x...):",
            parent=self.root,
        )
        if answer is None:
            return

        answer = answer.strip()
        if not answer:
            return

        target_idx = None
        try:
            if answer.startswith("0x") or answer.startswith("0X"):
                # Hex address — find containing chunk
                addr = int(answer, 16)
                for i, chunk in enumerate(self.chunks):
                    chunk_end = chunk.address + chunk.real_size
                    if chunk.address <= addr < chunk_end:
                        target_idx = i
                        break
                if target_idx is None:
                    # Try closest chunk below the address
                    for i in range(len(self.chunks) - 1, -1, -1):
                        if self.chunks[i].address <= addr:
                            target_idx = i
                            break
            else:
                target_idx = int(answer)
        except ValueError:
            return

        if target_idx is None or target_idx < 0 or target_idx >= len(self.chunks):
            return

        self.highlight_index = target_idx
        self.blink_on = True
        self.render()
        self._scroll_to_chunk(target_idx)

    def _scroll_to_chunk(self, idx: int) -> None:
        if idx not in self.chunk_items:
            return
        rect_id, _ = self.chunk_items[idx]
        bbox = self.canvas.bbox(rect_id)
        if bbox is None:
            return
        # Scroll so this chunk is visible
        _, y1, _, y2 = bbox
        scroll_region = self.canvas.cget("scrollregion")
        if scroll_region:
            parts = scroll_region.split()
            total_h = float(parts[3])
            if total_h > 0:
                frac = max(0, (y1 - 50)) / total_h
                self.canvas.yview_moveto(frac)

    def refresh(self) -> None:
        if self.refresh_fifo:
            # Signal GDB to re-extract data
            try:
                with open(self.refresh_fifo, "w") as f:
                    f.write("refresh\n")
            except OSError:
                pass
            # Poll for updated data file
            self.root.after(500, self._reload_data)
        elif self.data_file:
            self._reload_data()

    def _reload_data(self) -> None:
        if self.data_file and os.path.exists(self.data_file):
            try:
                with open(self.data_file, "r") as f:
                    data = f.read()
                self.chunks = chunks_from_json(data)
                self._update_status()
                self.highlight_index = None
                self.render()
            except Exception as e:
                print(f"heapviz: reload error: {e}", file=sys.stderr)

    def quit(self) -> None:
        if self.blink_after_id:
            self.root.after_cancel(self.blink_after_id)
        self.root.destroy()


def _generate_demo_chunks() -> List[HeapChunk]:
    """Generate realistic demo heap data for testing."""
    import random

    random.seed(42)
    base = 0x555555559000
    chunks = []
    addr = base

    # Simulate a heap with various chunk sizes
    patterns = [
        (0x20, True), (0x30, True), (0x20, False), (0x90, True),
        (0x30, False), (0x20, True), (0x410, True), (0x20, True),
        (0x30, False), (0x90, True), (0x20, True), (0x20, False),
        (0x30, True), (0x100, True), (0x20, False), (0x90, True),
        (0x50, True), (0x20, True), (0x30, False), (0x20, True),
        (0x80, True), (0x20, False), (0x40, True), (0x20, True),
        (0x100, True), (0x30, False), (0x20, True), (0x60, True),
        (0x20, False), (0x90, True), (0x30, True), (0x20, True),
    ]

    for size, in_use in patterns:
        chunks.append(HeapChunk(
            address=addr,
            size=size | 1,  # prev_inuse set
            real_size=size,
            in_use=in_use,
            prev_inuse=True,
            is_mmapped=False,
            non_main_arena=False,
            is_top=False,
        ))
        addr += size

    # Top chunk
    top_size = 0x20000
    chunks.append(HeapChunk(
        address=addr,
        size=top_size | 1,
        real_size=top_size,
        in_use=False,
        prev_inuse=True,
        is_mmapped=False,
        non_main_arena=False,
        is_top=True,
    ))

    return chunks


def main() -> None:
    if len(sys.argv) < 2:
        print(f"Usage: {sys.argv[0]} <json_file> [refresh_fifo]", file=sys.stderr)
        print(f"       {sys.argv[0]} --demo", file=sys.stderr)
        sys.exit(1)

    if sys.argv[1] == "--demo":
        chunks = _generate_demo_chunks()
        data_file = None
        refresh_fifo = None
    else:
        data_file = sys.argv[1]
        refresh_fifo = sys.argv[2] if len(sys.argv) > 2 else None
        with open(data_file, "r") as f:
            data = f.read()
        chunks = chunks_from_json(data)

    root = tk.Tk()
    root.geometry("1200x600")
    app = HeapVizApp(root, chunks, data_file=data_file, refresh_fifo=refresh_fifo)
    root.mainloop()


if __name__ == "__main__":
    main()
