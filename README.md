# heapelf

Set the initial program break (`brk`) in a copy of a dynamically linked
Linux x86-64 executable. Predicted addresses assume ASLR is disabled at launch.

```sh
heapelf ./program --heap-align 0x10000 --dry-run
heapelf ./program --heap-align 0x10000 -o ./program.aligned
```

Use `--heap-base` for an absolute address or `--heap-offset` for an offset
from the image base.
