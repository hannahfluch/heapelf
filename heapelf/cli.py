"""Command line interface. Never execute the input or overwrite a path."""

import argparse
import os
import shutil
import stat
import tempfile
from pathlib import Path

from .elf import plan_heap, read_image


def number(text):
    try:
        return int(text, 0)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected a decimal or hexadecimal integer, got {text!r}") from None


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="heapelf",
        description="Set the initial brk in a copy of a dynamically linked Linux x86-64 ELF.",
        epilog="Predictions assume ASLR is disabled at launch. This tool never runs the executable.",
        allow_abbrev=False,
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--heap-align",
        type=number,
        metavar="BYTES",
        help="round the initial break up to this power of two (minimum 4096)",
    )
    group.add_argument("--heap-base", type=number, metavar="ADDRESS", help="set an absolute page-aligned address")
    group.add_argument(
        "--heap-offset", type=number, metavar="BYTES", help="set a page-aligned offset from the image base"
    )
    parser.add_argument("input", type=Path, help="original executable")
    parser.add_argument("-o", "--output", type=Path, help="new executable path")
    parser.add_argument("--dry-run", action="store_true", help="show planned changes without writing")
    args = parser.parse_args(argv)
    if not args.dry_run and not args.output:
        parser.error("supply -o OUTPUT or use --dry-run")
    try:
        with args.input.open("rb") as source:
            mode = os.fstat(source.fileno()).st_mode
            if not stat.S_ISREG(mode) or mode & (stat.S_ISUID | stat.S_ISGID):
                raise ValueError("expected a regular file without setuid or setgid")
            plan = plan_heap(read_image(source), align=args.heap_align, address=args.heap_base, offset=args.heap_offset)
            if not args.dry_run:
                # Publish only a complete file. link() refuses existing names,
                # including symlinks and the input itself.
                with tempfile.NamedTemporaryFile(dir=args.output.parent, prefix=".heapelf-") as tmp:
                    source.seek(0)
                    shutil.copyfileobj(source, tmp)
                    plan.apply(tmp)
                    tmp.flush()
                    os.fchmod(tmp.fileno(), mode & 0o755)
                    os.link(tmp.name, args.output)
    except FileExistsError:
        parser.error(f"output already exists: {args.output}")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print("Predicted layout with ASLR disabled")
    print(f"  Image base   {plan.base:#x}")
    print(f"  Initial brk  {plan.before:#x} -> {plan.after:#x} (image + {plan.after - plan.base:#x})")
    print(f"  p_memsz      {plan.old_size:#x} -> {plan.new_size:#x}")
    print("Dry run, no file written" if args.dry_run else f"Wrote {args.output}")
    return 0
