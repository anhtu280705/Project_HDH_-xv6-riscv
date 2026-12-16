# xv6-riscv — Đề tài 3: Kernel Debugging and Observability Toolkit (`lockstat`)

Nhánh hiện tại (`feature/lockstat`) triển khai hoàn chỉnh module **Lock Statistics (`lockstat`)**, hệ thống kiểm thử tự động (`LS01`–`LS08`), stress runner, benchmark đo overhead và pipeline CI cho đề tài **Kernel Debugging and Observability Toolkit** trên nền `xv6-riscv-rev5`.

> **Trạng thái tích hợp trên nhánh `feature/lockstat`:**
> - **Module `lockstat` + Test Runner + CI (Việt — `viet241129`, MSSV `20233713`):** Đã hoàn thành và đóng băng kỹ thuật (Tuần 8).
> - **Module `kprof` (Tú) & `backtrace` (Sơn):** Chưa có trên nhánh `origin/main` tại thời điểm đồng bộ. Test tích hợp `IN01` giữ trạng thái `SKIP` với hook tự động phát hiện trong `test_runner.py`.

---

## 1. Cấu trúc tài liệu và mã nguồn liên quan

- `README` — Tài liệu gốc của xv6-riscv (được `Makefile` đóng gói vào `fs.img`, giữ nguyên).
- [`docs/design.md`](docs/design.md) — Kiến trúc bên trong kernel, cấu trúc dữ liệu, invariant đồng bộ, bảo vệ Use-After-Free và giới hạn hệ thống.
- [`docs/api.md`](docs/api.md) — Đặc tả ABI (`SYS_lockstat`, `SYS_lockstat_ctl`), `struct lockstat`, semantics snapshot/reset/enable-disable và hướng dẫn CLI.
- [`docs/handoff.md`](docs/handoff.md) — Nhật ký bàn giao trạng thái cuối kỳ phục vụ tích hợp nhánh `main` và đóng tag `final`.
- [`results/week6_stress/`](results/week6_stress/) — Log stress 10 lần trên `CPUS=1` và `CPUS=4` (Tuần 6).
- [`results/week7/`](results/week7/) — Báo cáo và log thô benchmark overhead 7 lần đo/điểm, long-stress 30 chu kỳ và demo Tuần 7.
- [`results/week8/`](results/week8/) — Bộ log kiểm thử hồi quy cuối kỳ (Tuần 8), báo cáo tổng hợp và bộ câu hỏi Q&A bảo vệ đồ án ([`results/week8/lockstat_report_and_qa.md`](results/week8/lockstat_report_and_qa.md)).

Các tệp nguồn chính của `lockstat`:

| Thành phần | Tệp | Vai trò |
|---|---|---|
| Kernel Spinlock & Registry | `kernel/spinlock.h`, `kernel/spinlock.c` | Bộ đếm per-lock, `lock_registry` (192 slot), `reg_lock`, seqlock `stat_seq`, baseline reset, runtime/compile-time toggle |
| Syscall Interface | `kernel/syscall.h`, `kernel/syscall.c`, `kernel/sysproc.c`, `kernel/types.h`, `kernel/defs.h` | `sys_lockstat` (chunked `copyout`), `sys_lockstat_ctl`, định nghĩa `struct lockstat` và `LOCKSTAT_CTL_*` |
| Lifecycle Hooks | `kernel/pipe.c`, `kernel/console.c` | `unregister_lock()` trước `kfree()` pipe; phím tắt `Ctrl-L` in thống kê console |
| User CLI & Tests | `user/lockstat.c`, `user/locktest.c`, `user/user.h`, `user/usys.pl` | Lệnh `lockstat`, suite `LS01`–`LS08`, `boundary`, `stress`, `longstress`, `pulse`, `bench`, `contention` |
| Build & Automation | `Makefile`, `test_runner.sh`, `test_runner.py`, `.github/workflows/lockstat_ci.yml` | Cờ `LOCKSTAT=0/1`, runner một lệnh, QEMU auto-reboot panic check, benchmark và CI |

---

## 2. Yêu cầu môi trường & Build

Yêu cầu toolchain chuẩn xv6-riscv:
- RISC-V GCC (`riscv64-linux-gnu-gcc` trên Linux hoặc `riscv64-elf-gcc` trên macOS)
- `qemu-system-riscv64` (>= 7.2)
- `python3`, `bc`, `perl`, `clang-format`

### Build mặc định (bật `lockstat`, `LOCKSTAT=1`)

```bash
make fmt
make clean && make fs.img
```

### Build tắt instrumentation tại compile-time (`LOCKSTAT=0`)

Biên dịch với cờ `-DLOCKSTAT_NO_INST` để loại bỏ toàn bộ mã đo và registry trong `kernel/spinlock.c` (`acquire()`, `initlock()`, `unregister_lock()`, `printalllockstat()`) trong khi giữ nguyên bố cục `struct spinlock` ở `kernel/spinlock.h` (dùng làm *Compile Baseline* cùng cấu trúc dữ liệu, lưu ý khác binary stock xv6 `4ded343` ở kích thước `struct spinlock`):

```bash
make clean && make LOCKSTAT=0 fs.img
```

> Lưu ý: Sau khi thử `LOCKSTAT=0`, cần `make clean && make fs.img` để quay lại bản `LOCKSTAT=1` vì `Makefile` không tự theo dõi thay đổi biến môi trường trong `.o`.

---

## 3. Sử dụng công cụ `lockstat` trong xv6

Khởi động xv6 trên QEMU (ví dụ 4 CPU):

```bash
make qemu CPUS=4
```

Các lệnh trong shell xv6:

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

---

## 4. Chạy kiểm thử, Stress, Benchmark và Demo tự động

Tất cả kiểm thử được đóng gói qua `./test_runner.sh` (bọc `test_runner.py`):

### 4.1. Suite kiểm thử tự động (`LS01`–`LS08`, boundary, CLI `--raw`, expected-panic)

```bash
# Chạy trên 4 CPU (18/18 case + hook IN01 nếu có kprof)
CPUS=4 ./test_runner.sh

# Chạy trên 1 CPU (kiểm chứng không deadlock/race đơn nhân, không ép spin contention > 0)
CPUS=1 ./test_runner.sh

# Ghi log vào đường dẫn chỉ định
CPUS=4 LOG_FILE=results/week8/suite_cpus4.log ./test_runner.sh
```

### 4.2. Kịch bản Demo tự động (5 bước khép kín trên QEMU)

```bash
./test_runner.sh --cpus 4 --demo
```

Demo tự động thực hiện 5 bước:
1. Kiểm tra `lockstat info` (`156/192`, `dropped=0`, `enabled=1`) và `lockstat reset`.
2. Chạy `locktest contention --cpus=4`, xếp hạng bằng `lockstat --sort=acquires` và `lockstat`.
3. Chạy `lockstat reset` → `usertests pipe1; usertests forkfork; usertests sharedfd` → `lockstat --sort=acquires` và `lockstat` để chứng minh các lock tranh chấp thực tế (`virtio_disk`, `wait_lock`, `proc`) trong `usertests` (bản mở rộng `usertests -q` + `lockstat` lưu tại [`results/week8/usertests_lockstat.log`](results/week8/usertests_lockstat.log)).
4. Chạy song song `locktest pulse 12 30 &; lockstat delta 1` để quan sát contention nóng (`pipe`, `proc`, `kmem`, `ftable`) theo thời gian thực.
5. Kiểm chứng đọc đồng thời không hỏng record (`locktest ls06`) và tràn bảng/tái sử dụng slot an toàn (`locktest ls08`).

### 4.3. Stress Test & Long-Stress Leak Check

```bash
# Stress tiêu chuẩn: 10 lượt QEMU độc lập mỗi cấu hình
./test_runner.sh --cpus 4 --stress 10
./test_runner.sh --cpus 1 --stress 10

# Long-stress đa chu kỳ: 10 boot QEMU x 3 chu kỳ liên tục = 30 chu kỳ, kiểm tra slot leak = 0
./test_runner.sh --cpus 4 --long-stress --stress-iters 10 --long-cycles 3
./test_runner.sh --cpus 1 --long-stress --stress-iters 10 --long-cycles 3
```

### 4.4. Overhead Benchmark

```bash
# Đo 7 lần xen kẽ cho 10 tổ hợp (Light CPUS=1/4, Contended CPUS=4, Periodic Reader)
./test_runner.sh --bench --bench-runs 7 --bench-report results/week8/overhead_report.md
```

### 4.5. Kiểm thử hồi quy xv6 gốc & Kiểm tra Checksum

```bash
./test-xv6.py usertests      # full usertests (log: results/week8/usertests_full.log)
./test-xv6.py -q usertests   # quick usertests (log: results/week8/usertests.log)
./test-xv6.py crash          # crash/log/orphan recovery (log: results/week8/crash.log)
sha256sum -c results/week8/SHA256SUMS
```
