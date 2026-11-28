#!/usr/bin/env python3

import os
import struct
import subprocess
import sys
import tempfile


SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
VERIFIER = os.path.join(SCRIPT_DIR, "verify_ksym.py")


def find_ksym(data):
    header = struct.unpack_from("<16sHHIQQQIHHHHHH", data, 0)

    shoff = header[6]
    shentsize = header[11]
    shnum = header[12]
    shstrndx = header[13]

    if shentsize < 64 or shstrndx >= shnum:
        raise ValueError("Invalid ELF section headers")

    sections = [
        struct.unpack_from(
            "<IIQQQQIIQQ", data, shoff + i * shentsize
        )
        for i in range(shnum)
    ]

    names_section = sections[shstrndx]
    names = data[
        names_section[4]:names_section[4] + names_section[5]
    ]

    for section in sections:
        start = section[0]
        end = names.find(b"\0", start)

        if end >= 0 and names[start:end] == b".ksym":
            return section[3], section[4]

    raise ValueError("Cannot find .ksym section")


def run_verifier(filename):
    return subprocess.run(
        [sys.executable, VERIFIER, filename],
        capture_output=True,
        text=True
    )


def expect_pass(filename):
    result = run_verifier(filename)

    if result.returncode != 0:
        raise AssertionError(
            "Valid ELF was rejected:\n" + result.stderr
        )

    print("[PASS] Original ELF accepted")


def expect_fail(filename, expected_error):
    result = run_verifier(filename)

    output = result.stdout + result.stderr

    if result.returncode == 0:
        raise AssertionError(
            f"Corrupted ELF was accepted: {expected_error}"
        )

    if expected_error not in output:
        raise AssertionError(
            f"Expected error '{expected_error}', got:\n{output}"
        )

    print(f"[PASS] Detected {expected_error}")


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 tools/test_verify_ksym.py kernel/kernel",
            file=sys.stderr
        )
        return 2

    source = sys.argv[1]

    with open(source, "rb") as f:
        original = bytearray(f.read())

    ksym_addr, ksym_offset = find_ksym(original)

    with tempfile.TemporaryDirectory(
        prefix="test_verify_ksym_"
    ) as temp_dir:

        # Baseline: ELF gốc phải hợp lệ.
        expect_pass(source)

        # Case 1: Sai địa chỉ symbol đầu tiên.
        data = bytearray(original)
        data[ksym_offset] ^= 1

        path = os.path.join(temp_dir, "bad_addr")
        with open(path, "wb") as f:
            f.write(data)

        expect_fail(path, "address mismatch")

        # Case 2: Sai kích thước symbol đầu tiên.
        data = bytearray(original)
        data[ksym_offset + 8] ^= 1

        path = os.path.join(temp_dir, "bad_size")
        with open(path, "wb") as f:
            f.write(data)

        expect_fail(path, "size mismatch")

        # Case 3: Sai ký tự đầu tiên trong tên symbol.
        data = bytearray(original)

        name_addr = struct.unpack_from(
            "<Q", data, ksym_offset + 16
        )[0]

        name_offset = ksym_offset + (name_addr - ksym_addr)
        data[name_offset] ^= 1

        path = os.path.join(temp_dir, "bad_name")
        with open(path, "wb") as f:
            f.write(data)

        expect_fail(path, "name mismatch")

        # Case 4: Name pointer không hợp lệ.
        data = bytearray(original)

        struct.pack_into(
            "<Q",
            data,
            ksym_offset + 16,
            0xffffffffffffffff
        )

        path = os.path.join(temp_dir, "bad_name_ptr")
        with open(path, "wb") as f:
            f.write(data)

        expect_fail(path, "invalid name pointer")

    print("Symbol verifier regression tests: PASS (5 checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
