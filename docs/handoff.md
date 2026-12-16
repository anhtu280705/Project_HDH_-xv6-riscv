# Handoff trạng thái module `lockstat` — Tuần 8 (Code Freeze)

```text
Thành viên / task / nhánh / commit:
- Việt (viet241129, MSSV 20233713) / Tuần 8 Code Freeze & Regression (`lockstat`, test runner, CI)
- Nhánh: feature/lockstat (PR #1)
- Backup tag Tuần 7: backup-week7-clean -> 6c63314
- Trạng thái hiện tại: Thay đổi Tuần 8 đã hoàn tất kiểm thử trên working tree sạch (chưa commit/push theo quy định review).

Context và mục tiêu:
- Hoàn thiện đóng băng kỹ thuật module `lockstat` (Tuần 8): tạo tag dự phòng `backup-week7-clean`, đồng bộ với `origin/main`, rà soát xóa code/warning thừa trên cả `LOCKSTAT=1` và `LOCKSTAT=0`, hoàn thiện tài liệu kiến trúc/API/demo/Q&A, cập nhật CI Tuần 8 và chạy khép kín toàn bộ kiểm thử hồi quy + stress + xv6 stock tests.

Thay đổi đã làm:
- Code cleanup, CLI & runner fixes:
  - kernel/defs.h: bỏ khai báo thừa `printf(char*, ...)` (kernel dùng `printk`).
  - kernel/console.c: bỏ `extern void printalllockstat(void);` thừa (đã có trong `defs.h`), chuẩn hóa comment `Ctrl-L`.
  - kernel/spinlock.c: đọc `proc[i].lock.acquisitions` bằng `__atomic_load_n`, bọc `#ifndef LOCKSTAT_NO_INST` trong `printalllockstat()`, và dùng `%u` cho unsigned counters trong `printlockstat()` (`kernel/printk.c` hỗ trợ `%u`).
  - user/usys.pl: xóa dòng trống thừa.
  - user/lockstat.c: kiểm tra biên `nd < MAX_LOCKS` ở nhánh `delta`, dùng `%u` in `failed_attempts`, bổ sung cờ `--raw` (định dạng TAB-delimited `ID\tNAME\tACQUIRES\tCONTENDED\tFAILED_SPINS`, kết hợp được với `--sort=acquires` / `--sort=contended` / `delta`), hỗ trợ `-h`/`--help`, `--sort=contended`, và báo lỗi rõ với option lạ.
  - test_runner.py: cập nhật đường dẫn mặc định sang `results/week8/`, thêm test `CLI: lockstat --raw` và `CLI: lockstat --raw --sort=acquires` kèm kiểm tra parser/sort invariant, sửa hook `IN01` thêm hậu kiểm `; echo IN01_DONE` sau `CONTENTION_TEST: [PASS]` để không kill QEMU sớm, và tích hợp bước demo `usertests` (`pipe1`, `forkfork`, `sharedfd`) + `lockstat` thành Step 3/5 trong `--demo`.
  - Xóa tệp thừa `llvm.sh` khỏi repository.
- Tài liệu, Checksum & CI:
  - README.md, docs/design.md, docs/api.md, docs/handoff.md: hoàn thiện hướng dẫn build/test/demo, đính chính mô tả `LOCKSTAT=0` (giữ nguyên 7 trường ở `kernel/spinlock.h`, chỉ bỏ instrumentation trong `spinlock.c`), bổ sung mô tả *chunked cursor* `< cursor` và giới hạn `uint32`.
  - results/week8/lockstat_report_and_qa.md, results/week9/: cập nhật số liệu Tuần 6–8, kịch bản demo 5 bước (kèm `usertests` + `lockstat`) và bộ Q&A kỹ thuật.
  - .github/workflows/lockstat_ci.yml: thêm `bc`, kiểm tra clean build cả `LOCKSTAT=0` và `LOCKSTAT=1`, đổi artifact sang `lockstat-week8-ci-results`.
  - results/week8/: lưu đầy đủ raw logs (gồm `usertests_lockstat.log`, `usertests_full.log`), tách `results/week8/SHA256SUMS` chuẩn (`0 WARNING`) và `results/week8/metadata.txt`.

API hoặc invariant thay đổi:
- Giữ nguyên hoàn toàn ABI nhân Tuần 7 (`SYS_lockstat = 27`, `SYS_lockstat_ctl = 25`, `struct lockstat`, `LOCKSTAT_CTL_RESET..STATUS`, `MAX_REG_LOCKS = 192`, `kernel/spinlock.h` không đổi).
- CLI `user/lockstat` bổ sung `--raw` (TAB-delimited), `-h`/`--help`, `--sort=contended`, in `%u` và trả mã lỗi `1` nếu truyền flag không hợp lệ.

Lệnh test, cấu hình, kết quả thật:
- Môi trường: WSL2 (`Linux 5.10.16.3-microsoft-standard-WSL2 x86_64`), `riscv64-linux-gnu-gcc 11.4.0`, `QEMU 9.0.2`, `clang-format 21.1.8`.
- `make fmt` + strict warning check (`-Wall -Wextra -Werror -Wunused-but-set-variable -Wunused-variable -Wunused-function` cho cả `LOCKSTAT=1` và `LOCKSTAT=0`): 0 lỗi, 0 warning.
- `make clean && make LOCKSTAT=0 fs.img` và `make clean && make fs.img`: PASS (0 warning).
- `CPUS=4 LOG_FILE=results/week8/suite_cpus4.log ./test_runner.sh`: 18/18 PASS (`IN01` SKIP do chưa có `kprof` trên `main`).
- `CPUS=1 LOG_FILE=results/week8/suite_cpus1.log ./test_runner.sh`: 18/18 PASS (`IN01` SKIP).
- `./test_runner.sh --cpus 4 --demo --log results/week8/demo_output.log`: 5/5 STEPS PASS (`results/week8/demo_output.log`, kèm dryrun `results/week9/demo_dryrun.log`).
- Chạy thực tế `CPUS=4`: `lockstat reset` → `usertests -q` → `lockstat --sort=acquires` → `lockstat` (`results/week8/usertests_lockstat.log`): `ALL TESTS PASSED`, ghi nhận contention nổi bật trên `virtio_disk`, `proc`, `wait_lock`, `log`, `kmem`.
- `./test-xv6.py usertests` (full `usertests`): `ALL TESTS PASSED` (`results/week8/usertests_full.log`).
- `./test-xv6.py -q usertests`: `ALL TESTS PASSED` (`results/week8/usertests.log`).
- `./test-xv6.py crash`: 3/3 `OK` (`log`, `forphan`, `dorphan`, `results/week8/crash.log`).
- `./test_runner.sh --cpus 4 --long-stress --stress-iters 10 --long-cycles 3`: 10/10 boots, 30/30 cycles PASS, `registry slot leaks=0` (`results/week8/long_stress_cpus4.log`).
- `./test_runner.sh --cpus 1 --long-stress --stress-iters 10 --long-cycles 3`: 10/10 boots, 30/30 cycles PASS, `registry slot leaks=0` (`results/week8/long_stress_cpus1.log`).
- `sha256sum -c results/week8/SHA256SUMS`: 100% `OK` (0 `WARNING`).

Chưa kiểm chứng / lỗi còn lại:
- `IN01` (`kprof` + `lockstat` integration) chưa chạy thực tế vì `origin/main` hiện chỉ có `AGENTS.md` và `Ke-hoach-va-phan-cong-de-tai-3-xv6.md`, chưa có module `kprof` (Tú) và `backtrace` (Sơn).
- `grind` dài chưa chạy trong phiên này (kế hoạch giao chính ở Sơn `IN04`, tuy nhiên full `usertests`, `usertests -q` và `crash` đã pass đầy đủ).
- Chưa tạo commit/push hay tag `final` (chờ Việt tự commit theo 2 mốc Tuần 8 & Tuần 9 rồi push kích hoạt CI).

Ảnh hưởng Tú / Sơn / Việt:
- Sơn: Cần lưu ý số syscall hiện của `lockstat` là `25` (`SYS_lockstat_ctl`) và `27` (`SYS_lockstat`) để tránh trùng khi tích hợp `Makefile`/syscall; nhánh `feature/lockstat` hiện giữ `README` gốc và thêm `README.md` riêng.
- Tú: Hook tự động phát hiện `kprof` (`user/kprof.c`, `kernel/kprof.c`, `_kprof` trong `Makefile`) đã nằm sẵn ở `test_runner.py:detect_kprof()` để kích hoạt `IN01` ngay khi `kprof` merge vào `main`.
- Việt: Review diff, commit & push lên `feature/lockstat`; sau khi nhóm merge cả 3 module vào `main`, chạy lại `./test_runner.sh` để xác nhận `IN01` chuyển từ `SKIP` sang `PASS`.

Bước tiếp theo và tiêu chí hoàn thành:
1. Việt review diff và commit/push lên nhánh `feature/lockstat` (PR `#1`).
2. Nhóm hoàn tất merge `backtrace`, `kprof`, `lockstat` vào `main`.
3. Chạy lại suite tích hợp (gồm `IN01`), full `usertests`, `grind`, rồi gắn tag `final` trên nhánh `main` sau clean build.
```
