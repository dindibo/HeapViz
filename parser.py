"""Extract heap chunk data from pwndbg's ptmalloc API.

This module is only importable inside GDB with pwndbg loaded.
"""

from __future__ import annotations

from typing import List, Set

import pwndbg.aglib.arch
import pwndbg.aglib.heap
from pwndbg.aglib.heap.ptmalloc import Arena, Bins, Chunk, GlibcMemoryAllocator, Heap

from models import HeapChunk


def _collect_free_addrs(allocator: GlibcMemoryAllocator, arena: Arena) -> Set[int]:
    """Collect chunk start addresses of all freed chunks from bins."""
    free_addrs: Set[int] = set()
    ptr_size = pwndbg.aglib.arch.ptrsize

    def _harvest_bin(bins: Bins | None) -> None:
        if bins is None:
            return
        for _size, b in bins.bins.items():
            for addr in b.fd_chain:
                if addr == 0:
                    continue
                # tcache fd_chain entries point to user data (fd field),
                # which is chunk_addr + 2*ptrsize.  Adjust back.
                if bins.bin_type.value == "tcachebins":
                    free_addrs.add(addr - 2 * ptr_size)
                else:
                    free_addrs.add(addr)

    try:
        _harvest_bin(allocator.fastbins(arena.address))
    except Exception:
        pass
    try:
        _harvest_bin(allocator.tcachebins())
    except Exception:
        pass
    try:
        _harvest_bin(allocator.unsortedbin(arena.address))
    except Exception:
        pass
    try:
        _harvest_bin(allocator.smallbins(arena.address))
    except Exception:
        pass
    try:
        _harvest_bin(allocator.largebins(arena.address))
    except Exception:
        pass

    return free_addrs


def parse_heap(arena_addr: int | None = None) -> List[HeapChunk]:
    """Walk the active heap and return a list of HeapChunk sorted by address.

    If arena_addr is None, uses the current thread's arena.
    """
    allocator = pwndbg.aglib.heap.current
    assert isinstance(allocator, GlibcMemoryAllocator)

    if arena_addr is not None:
        from pwndbg.aglib.heap.ptmalloc import Arena

        arena = Arena(arena_addr)
    else:
        arena = allocator.thread_arena
        if arena is None:
            raise RuntimeError("No arena found for the current thread")

    heap_obj = arena.active_heap
    free_addrs = _collect_free_addrs(allocator, arena)

    chunks: List[HeapChunk] = []
    for chunk in heap_obj:
        addr = chunk.address
        size = chunk.size if chunk.size is not None else 0
        real_size = chunk.real_size if chunk.real_size is not None else 0
        is_top = chunk.is_top_chunk
        in_use = (addr not in free_addrs) and (not is_top)

        chunks.append(
            HeapChunk(
                address=addr,
                size=size,
                real_size=real_size,
                in_use=in_use,
                prev_inuse=bool(chunk.prev_inuse),
                is_mmapped=bool(chunk.is_mmapped),
                non_main_arena=bool(chunk.non_main_arena),
                is_top=is_top,
            )
        )

    chunks.sort(key=lambda c: c.address)
    return chunks
