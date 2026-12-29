"""ELF layout calculations for native x86-64 Linux, with ASLR disabled."""

from __future__ import annotations

import os
import struct
from dataclasses import dataclass
from typing import BinaryIO, NamedTuple

PAGE = 4096
MAX_GROWTH = 1 << 30
DEFAULT_PIE = 0x555555554000
PHDR = struct.Struct("<II6Q")
PT_LOAD, PT_INTERP = 1, 3
ET_EXEC, ET_DYN = 2, 3


def require(condition, message):
    if not condition:
        raise ValueError(message)


def align_up(value, alignment):
    return (value + alignment - 1) & -alignment


class Segment(NamedTuple):
    kind: int
    flags: int
    offset: int
    vaddr: int
    paddr: int
    filesz: int
    memsz: int
    align: int


@dataclass(frozen=True)
class Image:
    pie: bool
    entry: int
    table: int
    loads: tuple[tuple[int, Segment], ...]

    @property
    def first(self):
        return self.loads[0][1].vaddr

    @property
    def base(self):
        if not self.pie:
            return self.first
        alignment = max(PAGE, *(h.align for _, h in self.loads))
        return DEFAULT_PIE & -alignment


def read_image(stream: BinaryIO) -> Image:
    stream.seek(0)
    header = stream.read(64)
    require(len(header) == 64 and header[:7] == b"\x7fELF\x02\x01\x01", "expected a little-endian ELF64 executable")
    kind, machine, version, entry, table = struct.unpack_from("<HHIQQ", header, 16)
    ehsize, size, count = struct.unpack_from("<HHH", header, 52)
    require(machine == 62 and kind in (ET_EXEC, ET_DYN) and version == 1, "expected an x86-64 executable or PIE")
    length = stream.seek(0, os.SEEK_END)
    require(
        ehsize == 64
        and table >= ehsize
        and size == PHDR.size
        and 0 < count <= 65536 // size
        and table + size * count <= length,
        "invalid or truncated ELF program header table",
    )
    stream.seek(table)
    headers = [Segment(*h) for h in PHDR.iter_unpack(stream.read(size * count))]
    loads = tuple((i, h) for i, h in enumerate(headers) if h.kind == PT_LOAD)
    require(
        loads and any(h.kind == PT_INTERP for h in headers), "expected a dynamically linked executable with PT_INTERP"
    )
    previous_end = 0
    for _, h in loads:
        require(
            h.filesz <= h.memsz
            and h.offset + h.filesz <= length
            and h.vaddr >= previous_end
            and h.vaddr + h.memsz < 1 << 47,
            "invalid or overlapping PT_LOAD segments",
        )
        require(
            h.align & (h.align - 1) == 0 and (h.vaddr - h.offset) % max(PAGE, h.align) == 0, "invalid PT_LOAD alignment"
        )
        previous_end = h.vaddr + h.memsz
    require(loads[-1][1].flags == 6, "expected a final read/write PT_LOAD segment")
    image = Image(kind == ET_DYN, entry, table, loads)
    require(image.first % PAGE == 0 and (not image.pie or image.first == 0), "unsupported first load segment address")
    require(not image.pie or image.base > 0, "unsupported PIE alignment")
    return image


@dataclass(frozen=True)
class Plan:
    base: int
    before: int
    after: int
    field: int
    old_size: int
    new_size: int

    def apply(self, stream: BinaryIO):
        if self.new_size != self.old_size:
            stream.seek(self.field)
            stream.write(struct.pack("<Q", self.new_size))


def plan_heap(
    image: Image,
    *,
    align: int | None = None,
    address: int | None = None,
    offset: int | None = None,
    image_base: int | None = None,
) -> Plan:
    require(sum(v is not None for v in (align, address, offset)) == 1, "choose exactly one heap setting")
    base = image.base if image_base is None else image_base
    index, last = image.loads[-1]
    # ET_EXEC virtual addresses are absolute. PIE addresses need the load bias.
    start = base - image.first + last.vaddr
    before = align_up(start + last.memsz, PAGE)
    if align is not None:
        require(
            align >= PAGE and align & (align - 1) == 0, "heap alignment must be a power of two of at least 4096 bytes"
        )
        target = align_up(before, align)
    elif offset is not None:
        target = base + offset
    else:
        target = address
    require(target % PAGE == 0, "heap address or offset must be 4 KiB aligned")
    require(target >= before, f"minimum heap address is {before:#x} (offset +{before - base:#x})")
    require(target < (1 << 47) - PAGE, "heap outside the supported user address range")
    require(target - before <= MAX_GROWTH, "extra mapped space exceeds 1 GiB")
    # Keep an already-satisfied layout byte-identical, including partial pages.
    new_size = last.memsz if target == before else target - start
    return Plan(base, before, target, image.table + index * PHDR.size + 40, last.memsz, new_size)
