# heapviz

Visual heap visualization tool for pwndbg.
Shows all heap chunks in the arena:
- In-use → red
- Freed → gray
- Highlighted chunk → blinking blue

## Installation

Add this line to your `~/.gdbinit`:

```gdb
source /path/to/your/heapviz_cmd.py
```

## Usage

Inside gdb/pwndbg:

```
heapviz
```

Keys:
- `G` → Highlight chunk/address
- `R` → Refresh
- `Q` → Quit
