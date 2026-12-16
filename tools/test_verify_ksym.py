#!/usr/bin/env python3

import os
import struct
import subprocess
import sys
import tempfile

from gen_ksym import read_elf_symbols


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

    for index, section in enumerate(sections):
        start = section[0]
        end = names.find(b"\0", start)

        if end >= 0 and names[start:end] == b".ksym":
            section_header_offset = shoff + index * shentsize
            return section[3], section[4], section_header_offset

    raise ValueError("Cannot find .ksym section")


def run_verifier(filename):
    return subprocess.run(
        [sys.executable, VERIFIER, filename],
        capture_output=True,
        text=True
    )


def write_case(directory, name, data):
    path = os.path.join(directory, name)

    with open(path, "wb") as f:
        f.write(data)

    return path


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

    ksym_addr, ksym_offset, ksym_header = find_ksym(original)

    with tempfile.TemporaryDirectory(
        prefix="test_verify_ksym_"
    ) as temp_dir:

        # Case 1: ELF gốc hợp lệ.
        expect_pass(source)

        # Case 2: Sai địa chỉ symbol đầu tiên.
        data = bytearray(original)
        data[ksym_offset] ^= 1
        expect_fail(
            write_case(temp_dir, "bad_addr", data),
            "address mismatch"
        )

        # Case 3: Sai kích thước symbol đầu tiên.
        data = bytearray(original)
        data[ksym_offset + 8] ^= 1
        expect_fail(
            write_case(temp_dir, "bad_size", data),
            "size mismatch"
        )

        # Case 4: Sai tên symbol đầu tiên.
        data = bytearray(original)
        name_addr = struct.unpack_from(
            "<Q", data, ksym_offset + 16
        )[0]
        name_offset = ksym_offset + (name_addr - ksym_addr)
        data[name_offset] ^= 1
        expect_fail(
            write_case(temp_dir, "bad_name", data),
            "name mismatch"
        )

        # Case 5: Name pointer không hợp lệ.
        data = bytearray(original)
        struct.pack_into(
            "<Q", data, ksym_offset + 16, 0xffffffffffffffff
        )
        expect_fail(
            write_case(temp_dir, "bad_name_ptr", data),
            "invalid name pointer"
        )

        # Case 6: ELF magic không hợp lệ.
        data = bytearray(original)
        data[0] = 0
        expect_fail(
            write_case(temp_dir, "bad_magic", data),
            "File is not an ELF file"
        )

        # Case 7: ELF class không phải ELF64.
        data = bytearray(original)
        data[4] = 1
        expect_fail(
            write_case(temp_dir, "bad_class", data),
            "Only ELF64 is supported"
        )

        # Case 8: ELF không phải little-endian.
        data = bytearray(original)
        data[5] = 2
        expect_fail(
            write_case(temp_dir, "bad_endian", data),
            "Only little-endian ELF is supported"
        )

        # Case 9: Section name string table index không hợp lệ.
        data = bytearray(original)
        struct.pack_into("<H", data, 62, 0xffff)
        expect_fail(
            write_case(temp_dir, "bad_shstrndx", data),
            "Invalid ELF section headers"
        )

        # Case 10: Section .ksym có sai loại.
        data = bytearray(original)
        struct.pack_into("<I", data, ksym_header + 4, 8)
        expect_fail(
            write_case(temp_dir, "bad_ksym_type", data),
            ".ksym is not PROGBITS"
        )

        # Case 11: Section .ksym khai báo vượt kích thước file.
        data = bytearray(original)
        struct.pack_into(
            "<Q", data, ksym_header + 32, len(data) + 4096
        )
        expect_fail(
            write_case(temp_dir, "bad_ksym_size", data),
            "Invalid .ksym section size"
        )

        # Case 12: Số lượng symbol trong bảng không khớp.
        data = bytearray(original)
        symbol_count = len(read_elf_symbols(source))
        count_offset = ksym_offset + 24 * symbol_count
        struct.pack_into("<Q", data, count_offset, 0)
        expect_fail(
            write_case(temp_dir, "bad_symbol_count", data),
            "Symbol count mismatch"
        )

    print("Symbol verifier regression tests: PASS (12 checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
