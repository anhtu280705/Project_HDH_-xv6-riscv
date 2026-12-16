# Project 26103 — Kernel Debugging & Observability Toolkit on `xv6-riscv`

Bộ công cụ quan sát và chẩn đoán nhân hệ điều hành `xv6-riscv` trên kiến trúc RISC-V 64-bit đa nhân (`RV64GC`), thực hiện cho môn Hệ điều hành (**Kỳ 20261 — Đề tài 3 / `26103` — ★★**).

Dự án bổ sung ba hệ thống con cốt lõi vào nhân xv6 mà vẫn giữ nguyên hành vi và khả năng vượt qua đầy đủ bộ kiểm thử hồi quy gốc:

1. **Frame-pointer Backtrace & Embedded Symbol Table (`bttest`, `panic_test`)**: Duyệt ngăn xếp bằng thanh ghi `s0`, nhúng bảng symbol `.ksym` qua quy trình link 2 lượt (0 drift), in tên hàm ngay khi `panic()` và đối chiếu khớp `addr2line`.
2. **Timer-driven Sampling Profiler (`kprof`)**: Lấy mẫu PC trong ngắt timer bằng vùng đệm per-CPU lock-free ($O(1)$), hỗ trợ dừng tĩnh (quiescent stop), phân tách kernel/user PC và giải mã tên hàm kernel.
3. **Spinlock Acquisition & Contention Statistics (`lockstat`)**: Theo dõi `acquisitions`, `contended_acquisitions` và `failed_attempts` trên từng spinlock với seqlock lock-free cho luồng đọc, xuất bảng chuẩn/`--raw` và cơ chế reset baseline-delta.

---

## Kiến trúc tổng thể (Architecture Overview)

```text
+-----------------------------------------------------------------------------+
|                                 USER SPACE                                  |
|  bttest / panic_test        kprof (top | fn | dump)      lockstat (info |   |
|  (Kiểm thử backtrace)       (Thống kê hot spot PC)       delta | --raw)     |
+-----------+---------------------------+--------------------------+----------+
            | SYS_bttest (23)           | SYS_kprof (26)           | SYS_lockstat_ctl (25)
            | SYS_panic_test (24)       |                          | SYS_lockstat (27)
+-----------v---------------------------v--------------------------v----------+
|                            SYSCALL DISPATCHER                               |
|                        kernel/syscall.c & sysproc.c                         |
+-----------+---------------------------+--------------------------+----------+
            |                           |                          |
+-----------v----------+    +-----------v----------+    +----------v----------+
| Backtrace & .ksym    |    | Sampling Profiler    |    | Spinlock Metrics    |
| - kernel/backtrace.c |    | - kernel/trap.c      |    | - kernel/spinlock.c |
| - kernel/ksym.c      |    |   (usertrap /        |    | - spin cục bộ khi   |
| - kernel/printk.c    |<---|    kerneltrap timer) |    |   chờ, seqlock      |
|   (panic hook)       |sym | - kernel/kprof.c     |    |   stat_seq,         |
| - .ksym cuối ELF     |    |   (per-CPU kcpu[])   |    |   registry[192]     |
+----------------------+    +----------------------+    +---------------------+
```

### Bảng System Call mở rộng ([kernel/syscall.h](kernel/syscall.h))

| Số hiệu | Tên Syscall | Module | Chức năng chính |
|---:|---|---|---|
| `23` | `SYS_bttest` | Backtrace | Chạy chuỗi gọi `backtrace_level1 -> backtrace_level2`, kiểm tra validation & `ksym_lookup` |
| `24` | `SYS_panic_test` | Backtrace | Kích hoạt `panic()` có chủ đích để kiểm chứng in symbolized kernel backtrace |
| `25` | `SYS_lockstat_ctl` | Lockstat | Điều khiển `reset`, `enable`, `disable`, truy vấn `cap`/`count`/`dropped`/`status` |
| `26` | `SYS_kprof` | Profiler | Điều khiển `start`, `stop`, `reset`, `status`, `read`, tra symbol kernel `sym` và test hooks |
| `27` | `SYS_lockstat` | Lockstat | Đọc snapshot thống kê spinlock theo từng chunk 8 bản ghi ra user space |

---

## Cấu trúc thư mục (Repository Layout)

```text
.
├── .github/workflows/       # CI GitHub Actions (build, fmt, usertests, lockstat_ci)
├── docs/                    # Tài liệu kỹ thuật (design.md, api.md, kprof.md, backtrace-week7.md), handoff, kế hoạch và hướng dẫn bảo vệ
├── kernel/                  # Mã nguồn nhân xv6 + backtrace.c, ksym.c, kprof.c, spinlock.c, pipe.c, console.c
├── mkfs/                    # Công cụ tạo ảnh đĩa fs.img của xv6
├── results/                 # Dữ liệu thực nghiệm tổ chức theo module:
│   ├── backtrace/           #   Logs baseline/final clean build & symbol verifier
│   ├── kprof/               #   runs/, stress/ (20 lượt, 300/300 PASS), bench/ (raw & summary)
│   ├── lockstat/            #   stress/ (CPUS=1 & CPUS=4), bench/ (overhead_report.md)
│   ├── integration/         #   Logs kiểm chứng tích hợp IN01, usertests, grind trên main
│   ├── week8/               #   Logs đóng băng Tuần 8 lockstat (usertests_lockstat.log, SHA256SUMS, báo cáo)
│   └── week9/               #   Báo cáo, kịch bản demo, Q&A và dry-run log lockstat Tuần 9
├── scripts/                 # Automation, host test runner (test_runner.sh/.py) & benchmark
├── tools/                   # Quy trình 2-pass symbol table (gen_ksym.py, verify_ksym.py)
├── user/                    # Công cụ & test user space (bttest, panic_test, kprof, kproftest, kbench, lockstat, locktest)
├── AGENTS.md                # Quy ước kỹ thuật và invariants bắt buộc của dự án
└── Makefile                 # Quy trình biên dịch 2-pass link, test-ksym, qemu và fmt
```

---

## Cài đặt & Biên dịch nhanh (Quick Start)

### Yêu cầu môi trường
Trên Ubuntu / Debian:
- RISC-V toolchain: `gcc-riscv64-linux-gnu`, `binutils-riscv64-linux-gnu` (hoặc `riscv64-unknown-elf-gcc`)
- Trình giả lập: `qemu-system-riscv64` (>= 7.2)
- Công cụ hỗ trợ: `python3`, `clang-format`, `bc`, `perl`, `make`

### Biên dịch và khởi động QEMU

```bash
# 1. Clean build kernel (2-pass link + kiểm tra 0 drift cho .ksym) và ảnh đĩa fs.img
make clean
make -j4 kernel/kernel fs.img

# 2. Khởi động xv6 trên QEMU với 4 CPU (thoát bằng Ctrl-A rồi X)
make CPUS=4 qemu
```

Các cờ cấu hình build tùy chọn:
- `LOCKSTAT=0`: Biên dịch với `-DLOCKSTAT_NO_INST` để loại bỏ toàn bộ mã đo và registry trong `kernel/spinlock.c` (`acquire()`, `initlock()`, `unregister_lock()`, `printalllockstat()`) trong khi giữ nguyên bố cục `struct spinlock` ở `kernel/spinlock.h` (dùng làm *Compile Baseline*). Khi chuyển lại bản mặc định `LOCKSTAT=1`, cần chạy `make clean && make fs.img`.
- `KPROF_TEST=0`: Loại bỏ test hooks nội bộ (`KPROF_CMD_TEST_SPIN`, `KPROF_CMD_TEST_SETCAP`) khỏi kernel.

---

## Hướng dẫn sử dụng & Demo trong xv6 shell

### 1. Stack Backtrace & Symbol Table
```sh
$ bttest        # Kiểm thử call-chain backtrace, validation và ksym_lookup
$ panic_test    # Kích hoạt panic() để kiểm chứng in symbolized kernel backtrace (halt QEMU)
```
Đối chiếu địa chỉ với ELF cuối cùng từ host:
```bash
riscv64-linux-gnu-addr2line -e kernel/kernel -f -i <hex_address>
```

### 2. Timer-Driven Sampling Profiler (`kprof`)
```sh
$ kprof start       # Bắt đầu thu mẫu trên tất cả CPU
$ kbench cpu 500    # Chạy workload mẫu
$ kprof stop        # Dừng tĩnh (đợi mọi CPU thoát kprof_sample)
$ kprof fn          # Thống kê hot spot gộp theo tên hàm kernel
$ kprof top 10      # Thống kê theo (mode, pid, pc)
$ kprof dump 20     # In danh sách mẫu thô kèm tên hàm
$ kprof reset       # Xóa dữ liệu (chỉ hợp lệ khi profiler đã stop)
```
*(Ghi chú: Mẫu thu ở user mode luôn gắn `pid` và giữ nhãn `<user>`, tuyệt đối không giải mã nhầm bằng bảng symbol của kernel.)*

### 3. Spinlock Statistics (`lockstat`)

Các lệnh hỗ trợ trong shell xv6:

| Lệnh | Mô tả |
|---|---|
| `lockstat` | Snapshot toàn bộ lock có `acquisitions > 0` từ mốc baseline gần nhất, sắp xếp giảm dần theo `CONTENDED` (tie-break theo `FAILED_SPINS`) |
| `lockstat --sort=acquires` | Sắp xếp giảm dần theo số lượt `ACQUIRES` |
| `lockstat --sort=contended` | Tương đương `lockstat` mặc định |
| `lockstat --raw` | Xuất bảng máy đọc ổn định phân tách bằng TAB (`ID\tNAME\tACQUIRES\tCONTENDED\tFAILED_SPINS`), hỗ trợ kết hợp `--raw --sort=acquires` |
| `lockstat info` | In trạng thái registry: `active`, `capacity` (192), `dropped` và cờ `enabled` |
| `lockstat reset` | Đặt lại baseline về 0 logic cho các lượt đo tiếp theo (baseline-delta an toàn đồng thời) |
| `lockstat delta [giây] [--raw]` | Đo biến thiên counter trong khoảng `giây * 10` ticks (mặc định 1 giây = 10 ticks) mà không cần `reset` |
| `lockstat enable` (hoặc `on`) | Bật ghi nhận counters lúc runtime |
| `lockstat disable` (hoặc `off`) | Tạm dừng ghi nhận counters lúc runtime |
| `Ctrl-L` (trong QEMU console) | Gọi `printalllockstat()` trực tiếp từ interrupt console để in nhanh các lock chính |

Ví dụ demo nhanh và demo lock contention trên `usertests`:
```sh
$ lockstat reset
$ locktest contention --cpus=4
$ lockstat --sort=acquires
$ lockstat
```
Demo lock contention trên bộ kiểm thử chuẩn của xv6 (bản log đầy đủ với `usertests -q` lưu tại [results/week8/usertests_lockstat.log](results/week8/usertests_lockstat.log)):
```sh
$ lockstat reset
$ usertests -q
$ lockstat
```

---

## Kiểm thử tự động & Đánh giá Overhead

| Hạng mục kiểm thử | Lệnh chạy | Kết quả xác minh |
|---|---|---|
| Code style & ELF `.ksym` | `make fmt && git diff --exit-code && make test-ksym` | `211 symbols` (0 drift), **12/12 checks PASS** |
| Sampling Profiler suite | `python3 scripts/run_kprof_tests.py --cpus 4 --repeat 1` | **15/15 PASS** (`CPUS=1` & `CPUS=4`); Stress 20 lượt: **300/300 PASS** |
| Lockstat & Tích hợp `IN01` | `CPUS=4 ./scripts/test_runner.sh` | **19/19 PASS** (`CPUS=4`, gồm `LS01`–`LS08`, CLI `--raw`, Expected-Panic & `IN01`) |
| Hồi quy xv6 gốc | `usertests -q` / `./test-xv6.py crash` | `ALL TESTS PASSED`, crash recovery OK |

### Các chế độ mở rộng của `scripts/test_runner.sh` (`lockstat`)
```bash
# Kịch bản demo tự động 5 bước khép kín (gồm usertests pipe1/forkfork/sharedfd & lockstat delta 1)
./scripts/test_runner.sh --cpus 4 --demo

# Stress tiêu chuẩn (10 lượt QEMU độc lập) & Long-stress 30 chu kỳ kiểm tra leak = 0
./scripts/test_runner.sh --cpus 4 --stress 10
./scripts/test_runner.sh --cpus 4 --long-stress --stress-iters 10 --long-cycles 3

# Benchmark overhead 7 lượt/điểm (10 tổ hợp Light CPUS=1/4, Contended CPUS=4, Periodic Reader)
./scripts/test_runner.sh --bench --bench-runs 7
```

Tóm tắt kết quả đo **Overhead** (chi tiết phương pháp và raw data xem trong báo cáo bên dưới):
- **`kprof`** ([summary.csv](results/kprof/bench/summary.csv)): Sai lệch trung bình trên `cpu 500` và `sys 50` nằm trong khoảng `-5.9%` đến `+2.1%` (trong biên độ 1 tick = `100 ms`).
- **`lockstat`** ([overhead_report.md](results/lockstat/bench/overhead_report.md)): Trên tải nhẹ 7 lượt/điểm, overhead trung bình là **+1.49%** (`CPUS=1`) và **+0.54%** (`CPUS=4`) so với bản compile tắt hoàn toàn (`LOCKSTAT=0`); đọc snapshot định kỳ không gây nghẽn đáng kể cho worker.

---

## Tài liệu tham khảo nội bộ

- Hướng dẫn tổng hợp kiến thức, kịch bản demo & Q&A bảo vệ: [docs/presentation-guide.md](docs/presentation-guide.md)
- Tài liệu bàn giao trạng thái final: [docs/handoff.md](docs/handoff.md)
- Đặc tả kỹ thuật Backtrace & Symbol Verifier: [docs/backtrace-week7.md](docs/backtrace-week7.md)
- Đặc tả kỹ thuật Sampling Profiler (`kprof`): [docs/kprof.md](docs/kprof.md)
- Thiết kế nội bộ & ABI của `lockstat`: [docs/design.md](docs/design.md), [docs/api.md](docs/api.md)
- Báo cáo, kịch bản demo & Q&A module `lockstat`: [results/week8/lockstat_report_and_qa.md](results/week8/lockstat_report_and_qa.md), [results/week9/report_lockstat_viet.md](results/week9/report_lockstat_viet.md), [results/week9/demo_script_viet.md](results/week9/demo_script_viet.md), [results/week9/qa_lockstat_viet.md](results/week9/qa_lockstat_viet.md)
- Kế hoạch & phân công ban đầu: [docs/project-plan.md](docs/project-plan.md)
- Nhật ký khởi tạo Tuần 1: [docs/week-01-log.md](docs/week-01-log.md)
- Quy ước kỹ thuật & kernel invariants: [AGENTS.md](AGENTS.md)

---

## Thành viên nhóm & Phân công

| Thành viên | MSSV | GitHub | Module phụ trách |
|---|---|---|---|
| **Nguyễn Anh Tú** *(Nhóm trưởng)* | `20233691` | [@anhtu280705](https://github.com/anhtu280705) | Timer-driven Sampling Profiler (`kprof`), benchmark overhead, tích hợp symbol kernel |
| **Trần Thái Sơn** | `20233625` | [@tranthaison543-cmyk](https://github.com/tranthaison543-cmyk) | Frame-pointer Backtrace, 2-pass Embedded Symbol Table (`.ksym`), `panic()` hook |
| **Nguyễn Tuấn Việt** | `20233713` | [@viet241129](https://github.com/viet241129) | Per-lock Spinlock Statistics (`lockstat`), host test runner & GitHub Actions CI |

*(Mã nguồn nền tảng dựa trên MIT `xv6-riscv`; giấy phép gốc xem tại [LICENSE](LICENSE) và [README](README).)*
