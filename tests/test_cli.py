"""Integration tests with real ELF executables built in a private directory."""

import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from heapelf.elf import PHDR, read_image

ROOT = Path(__file__).resolve().parents[1]


class HeapElfTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.pie = cls.root / "pie"
        cls.fixed = cls.root / "fixed"
        source = """
        #include <unistd.h>
        #include <stdio.h>
        extern char __executable_start;
        int main(void) {
            void *brk = sbrk(0);
            printf("%p %p\\n", (void *)&__executable_start, brk);
            return 0;
        }
        """
        for path, flag in [(cls.pie, "-pie"), (cls.fixed, "-no-pie")]:
            subprocess.run(["cc", "-x", "c", "-fPIE", flag, "-", "-o", path], input=source, text=True, check=True)

    def cli(self, *args, error=False):
        result = subprocess.run(
            [sys.executable, "-m", "heapelf", *args], text=True, check=False, capture_output=True, cwd=ROOT
        )
        self.assertEqual(result.returncode, 2 if error else 0, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result.stderr if error else result.stdout

    def observe(self, path):
        if (
            not shutil.which("setarch")
            or subprocess.run(["setarch", "x86_64", "-R", "true"], check=False, capture_output=True).returncode
        ):
            self.skipTest("setarch -R is unavailable on this host")
        data = subprocess.check_output(["setarch", "x86_64", "-R", path])
        return tuple(int(x, 16) for x in data.split())

    def test_execution(self):
        for path in (self.pie, self.fixed):
            base, before = self.observe(path)
            for flag, value, expected in [
                ("--heap-base", base + 0x200000, base + 0x200000),
                ("--heap-offset", 0x300000, base + 0x300000),
                ("--heap-align", 65536, (before + 65535) & -65536),
            ]:
                with self.subTest(path=path, flag=flag):
                    output = self.root / (path.name + flag)
                    original = path.read_bytes()
                    self.cli(path, flag, hex(value), "-o", output)
                    self.assertEqual(path.read_bytes(), original)
                    self.assertEqual(self.observe(output), (base, expected))
                    self.assertTrue(output.stat().st_mode & stat.S_IXUSR)

    def test_only_memsz_changes(self):
        output = self.root / "check"
        self.cli(self.pie, "--heap-offset", "1048576", "-o", output)
        with self.pie.open("rb") as f:
            elf = read_image(f)
        index, _ = elf.loads[-1]
        field = elf.table + index * PHDR.size + 40
        old, new = self.pie.read_bytes(), output.read_bytes()
        self.assertNotEqual(old, new)
        self.assertEqual(old[:field], new[:field])
        self.assertEqual(old[field + 8 :], new[field + 8 :])

    def test_noop_and_dry_run(self):
        output = self.root / "noop"
        args = [self.pie, "--heap-align", "4096", "-o", output]
        self.assertIn("Dry run", self.cli(*args, "--dry-run"))
        self.assertFalse(output.exists())
        self.cli(*args)
        self.assertEqual(self.pie.read_bytes(), output.read_bytes())

    def test_never_overwrite(self):
        original = self.pie.read_bytes()
        alias = self.root / "alias"
        alias.symlink_to(self.pie)
        for out in (alias, self.pie):
            self.assertIn("already exists", self.cli(self.pie, "--heap-offset", "0x200000", "-o", out, error=True))
        self.assertEqual(self.pie.read_bytes(), original)
        self.assertFalse(list(self.root.glob(".heapelf-*")))

    def test_reject_invalid_settings(self):
        for args in [
            ["--heap-align", "0"],
            ["--heap-align", "0x3000"],
            ["--heap-base", "0x400000"],
            ["--heap-offset", "0x1"],
            ["--heap-offset", "0x80000000"],
            ["--heap-offset", "0x20000", "--heap-align", "4096"],
        ]:
            with self.subTest(args=args):
                self.cli(self.pie, *args, "--dry-run", error=True)
        self.cli(self.pie, "--heap-align", "0x10000", error=True)

    def test_invalid_input(self):
        path = self.root / "bad"
        for content in [b"not an executable", self.pie.read_bytes()[:64]]:
            path.write_bytes(content)
            self.cli(path, "--heap-align", "4096", "--dry-run", error=True)
