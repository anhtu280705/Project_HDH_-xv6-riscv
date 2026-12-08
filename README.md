# Project 26103 — Kernel Debugging and Observability Toolkit on xv6-riscv

**Operating Systems Course (Kỳ 20261) — Đề tài 3 (`26103` — ★★)**  
Repository chính thức chứa mã nguồn hợp nhất cả 3 module trên hệ điều hành `xv6-riscv`.

## 1. Thành viên nhóm & Phân công

| Thành viên | MSSV | GitHub | Module chính | Syscalls |
|---|---|---|---|---|
| **Nguyễn Anh Tú** (Nhóm trưởng) | `20233691` | `@anhtu280705` | Timer-driven Sampling Profiler (`kprof`) | `SYS_kprof (26)` |
| **Trần Thái Sơn** | `20233625` | `@tranthaison543-cmyk` | Frame-pointer Backtrace & Embedded Symbol Table | `SYS_bttest (23)`, `SYS_panic_test (24)` |
| **Nguyễn Tuấn Việt** | `20233713` | `@viet241129` | Per-lock Spinlock Statistics (`lockstat`) & Test Runner / CI | `SYS_lockstat_ctl (25)`, `SYS_lockstat (27)` |

---

## 2. Yêu cầu môi trường & Biên dịch nhanh

Trên Ubuntu/Debian (đã cài `gcc-riscv64-linux-gnu`, `binutils-riscv64-linux-gnu`, `qemu-system-riscv64`, `python3`):

```bash
# Clean build toàn bộ kernel, embedded .ksym symbol table (tự động kiểm tra 0 drift + ELF integrity) và fs.img
make clean
make -j4 kernel/kernel fs.img

# Khởi động xv6 trên QEMU (mặc định CPUS=3, có thể đổi sang CPUS=1 hoặc CPUS=4)
make CPUS=4 qemu
```

*(Thoát QEMU bằng tổ hợp phím `Ctrl-A` rồi nhấn `X`.)*

---

## 3. Hướng dẫn chạy & Demo 3 công cụ trong xv6 shell

### A. Stack Backtrace & Embedded Symbol Table (Sơn)
- `bttest`: kiểm thử call-chain backtrace (`backtrace_level2 -> backtrace_level1 -> sys_bttest -> syscall -> usertrap`), `backtrace_validation_test` và `ksym_test`.
- `panic_test`: kích hoạt `panic()` có chủ đích để kiểm chứng in symbolized kernel backtrace khi crash.
- Đối chiếu địa chỉ bằng toolchain trên host:
  ```bash
  riscv64-linux-gnu-addr2line -e kernel/kernel -f -i <hex_address>
  ```

### B. Timer-Driven Sampling Profiler (`kprof` — Tú)
```sh
$ kprof start
$ kbench cpu 500
$ kprof stop
$ kprof fn
$ kprof top
$ kprof dump
$ kprof reset
```

### C. Spinlock Acquisition & Contention Statistics (`lockstat` — Việt)
```sh
$ lockstat reset
$ locktest contention --cpus=4
$ lockstat
$ lockstat --sort=acquires
$ lockstat info
$ lockstat delta 1
```
Hoặc demo lock contention khi chạy bộ kiểm thử chuẩn của xv6:
```sh
$ lockstat reset
$ usertests -q
$ lockstat
```

---

## 4. Bộ kiểm thử tự động trên nhánh `main`

```bash
# 1. Xác minh định dạng code và bảng symbol .ksym (12 checks biến dị ELF)
make fmt && git diff --exit-code
make test-ksym

# 2. Kiểm thử Sampling Profiler (15/15 PASS trên cả CPUS=1 và CPUS=4)
python3 scripts/run_kprof_tests.py --cpus 1 --repeat 1 --logdir results/integration-main
python3 scripts/run_kprof_tests.py --cpus 4 --repeat 1 --logdir results/integration-main

# 3. Kiểm thử Lockstat (LS01-LS08, CLI, Expected-Panic) & Tích hợp 3 công cụ (IN01)
CPUS=4 ./test_runner.sh
CPUS=1 ./test_runner.sh

# 4. Kiểm thử hồi quy xv6 gốc (crash recovery + full usertests)
./test-xv6.py crash
# Hoặc chạy `usertests -q` bên trong `make CPUS=3 qemu`
```

---

## 5. Tài liệu liên quan

- Quy tắc & invariants dự án: `AGENTS.md`
- Tài liệu kỹ thuật Sampling Profiler: `docs/kprof.md`
- Báo cáo kỹ thuật Backtrace Tuần 7: `docs/backtrace-week7.md`
- Báo cáo Benchmark Overhead Lockstat Tuần 7: `results/week7/overhead_report.md`
- Dữ liệu Benchmark Overhead kprof Tuần 7: `results/kprof-bench/summary.csv`, `results/kprof-bench/raw.csv`
- Raw logs kiểm chứng hợp nhất trên `main`: `results/integration-main/`

---

*(Mã nguồn nền tảng dựa trên MIT `xv6-riscv`; giấy phép gốc xem tại `LICENSE` và `README`.)*
