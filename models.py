"""HeapChunk data model for heapviz."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from typing import List


@dataclass
class HeapChunk:
    address: int
    size: int        # raw size field (includes flag bits)
    real_size: int   # size with flag bits masked off
    in_use: bool     # True = allocated, False = in a free list
    prev_inuse: bool
    is_mmapped: bool
    non_main_arena: bool
    is_top: bool

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> HeapChunk:
        return cls(**d)


def chunks_to_json(chunks: List[HeapChunk]) -> str:
    return json.dumps({"chunks": [c.to_dict() for c in chunks]})


def chunks_from_json(data: str) -> List[HeapChunk]:
    obj = json.loads(data)
    return [HeapChunk.from_dict(d) for d in obj["chunks"]]
