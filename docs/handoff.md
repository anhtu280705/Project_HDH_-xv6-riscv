# CONTEXT BÀN GIAO (HANDOFF) — ĐỒ ÁN XV6 OBSERVABILITY (NHÓM 26103)

**Ngày cập nhật:** 16/12/2026  
**Trạng thái hiện tại:** **ĐÃ TÍCH HỢP `main` (`af11767`/`dd7442f`) + ĐỒNG BỘ PR #5 (`feature/lockstat` Tuần 8–9)**  
**Mục đích:** Ghi nhận trạng thái thực tế của cả 3 module sau khi hợp nhất trên nhánh `main` cùng các hoàn thiện đóng băng Tuần 8–9 của `lockstat`, kết quả kiểm chứng, benchmark và tài liệu phục vụ bảo vệ đồ án.

---

## 1. Thông tin chung về đề tài và thành viên

- **Tên môn học:** Operating Systems (Kỳ 20261)
- **Mã đề tài:** `26103` — Đề tài 3: *Kernel Debugging and Observability Toolkit on xv6-riscv* (★★)
- **Repository GitHub:** `https://github.com/anhtu280705/Project_HDH_-xv6-riscv.git`
- **Thư mục local:** `/home/tu/BTL/Project_HDH_-xv6-riscv`
- **Nhánh & Tag phát hành:** `main` — commit `af11767` (`tag: final`), cấu trúc thư mục chuẩn hóa tại `dd7442f`, tích hợp bản hoàn thiện `feature/lockstat` (Tuần 8–9, PR #5)
- **Phân công 3 thành viên:**
  1. **Nguyễn Anh Tú (`anhtu280705`, MSSV `20233691`, Nhóm trưởng):** Module **Timer-driven Sampling Profiler (`kprof`)**, trap timer hooks, per-CPU sample buffers, benchmark overhead và tích hợp symbol kernel.
  2. **Trần Thái Sơn (`tranthaison543-cmyk`, MSSV `20233625`):** Module **Frame-pointer Backtrace & Embedded Symbol Table**, 2-pass linker script & `.ksym` verifier, tích hợp `panic()`.
  3. **Nguyễn Tuấn Việt (`viet241129`, MSSV `20233713`):** Module **Lock Statistics (`lockstat`)**, spinlock instrumentation, seqlock/registry, test runner & GitHub Actions CI.

---

## 2. Kiến trúc hợp nhất và Quy ước dùng chung trên `main`

- **Cấu trúc thư mục:** Mã nguồn xv6 nằm tại root repository (`Makefile`, `kernel/`, `user/`, `docs/`, `tools/`, `scripts/`, `results/`).
- **Bảng System Call mới trong `kernel/syscall.h`:**
  - `SYS_bttest = 23` (Sơn — kiểm thử call chain backtrace & `ksym_lookup`)
  - `SYS_panic_test = 24` (Sơn — kích hoạt `panic()` có chủ đích để kiểm chứng backtrace khi crash)
  - `SYS_lockstat_ctl = 25` (Việt — reset/enable/disable/info registry lockstat)
  - `SYS_kprof = 26` (Tú — start/stop/reset/status/read/sym + test hooks khi `KPROF_TEST=1`)
  - `SYS_lockstat = 27` (Việt — đọc snapshot thống kê lock theo chunk ra user space)
- **In ấn & Code Style:** Kernel dùng `printk(...)` (`kernel/printk.c`); toàn bộ code tuân thủ `.clang-format` (`make fmt && git diff --exit-code`).

---

## 3. Hiện trạng chi tiết 3 Module trên `main`

### 3.1. Module 1: Backtrace & Embedded Symbol Table (Sơn)
- **File chính:** `kernel/backtrace.c`, `kernel/ksym.c`, `kernel/ksym.h`, `kernel/ksymtab_stub.S`, `kernel/printk.c`, `kernel/kernel.ld`, `tools/gen_ksym.py`, `tools/verify_ksym.py`, `tools/test_verify_ksym.py`, `user/bttest.c`, `user/panic_test.c`.
- **Cơ chế:**
  - Duyệt stack theo RISC-V frame pointer (`s0`), kiểm tra alignment 8-byte, phạm vi trang stack hiện tại `[stack_bottom + 16, stack_top)` và tiến triển đơn điệu `previous_fp > fp`.
  - Tra cứu symbol bằng `ksym_lookup(return_address - 1, ...)` (trừ 1 để khớp cả lệnh gọi nén 2-byte `c.jalr` lẫn 4-byte `jal`/`jalr` của RV64GC), sử dụng binary search không cấp phát động, an toàn trong `panic()`.
  - Quy trình build 2-pass trong `Makefile`: `kernel.base` (với `ksymtab_stub.o`) → `tools/gen_ksym.py` sinh `kernel/ksymtab.S` → link `kernel/kernel` với `ksymtab.o` → `gen_ksym.py --verify` (0 drift) + `verify_ksym.py` kiểm tra toàn vẹn ELF & section `.ksym`.
- **Kiểm chứng:** `verify_ksym.py` đạt **211 symbols** trên `kernel/kernel`; `make test-ksym` đạt **12/12 checks PASS**; `bttest` và `panic_test` PASS, khớp `riscv64-linux-gnu-addr2line`.

### 3.2. Module 2: Timer-driven Sampling Profiler & `kprof` (Tú)
- **File chính:** `kernel/kprof.c`, `kernel/kprof.h`, `kernel/trap.c`, `user/kprof.c`, `user/kproftest.c`, `user/kbench.c`, `scripts/run_kprof_tests.py`, `scripts/bench_kprof.py`, `docs/kprof.md`.
- **Cơ chế:**
  - Hook trong `usertrap()` (`kprof_sample(p->trapframe->epc, 1)`) và `kerneltrap()` (`kprof_sample(sepc, 0)`) khi `which_dev == 2`.
  - Mỗi CPU có buffer riêng `kcpu[NCPU]` (`KPROF_PER_CPU = 256` mẫu): đường ngắt timer hoàn toàn lock-free, $O(1)$, không alloc, không `printk`, không tra cứu symbol. Tràn buffer ghi nhận vào `dropped`.
  - Đồng bộ hóa: `kprof_stop()` dùng `__atomic_store_n(..., __ATOMIC_SEQ_CST)` và chờ cờ `busy` của mọi CPU về 0 (quiescent stop); các lệnh control/copyout được tuần tự hóa bằng `sleeplock kprof_ctl`; `RESET` từ chối khi đang chạy.
  - Tích hợp symbol kernel: `user/kprof.c` hỗ trợ `kprof top`, `kprof fn`, `kprof dump` gọi `KPROF_CMD_SYM` để giải mã kernel PC qua `ksym_lookup`, tuyệt đối không giải mã user PC bằng bảng symbol kernel.
- **Kiểm chứng:** `kproftest` đạt **15/15 PASS** trên `CPUS=1` và `CPUS=4`; stress 20 lượt (`10x CPUS=1 + 10x CPUS=4`) đạt **300/300 PASS** (`results/kprof/stress/summary.txt`); benchmark overhead 5 lượt/điểm lưu tại `results/kprof/bench/summary.csv`.

### 3.3. Module 3: Lock Statistics & `lockstat` (Việt)
- **File chính:** `kernel/spinlock.c`, `kernel/spinlock.h`, `kernel/sysproc.c`, `kernel/pipe.c`, `kernel/console.c`, `user/lockstat.c`, `user/locktest.c`, `scripts/test_runner.py`, `scripts/test_runner.sh`, `.github/workflows/lockstat_ci.yml`, `docs/design.md`, `docs/api.md`.
- **Cơ chế:**
  - Đo 3 metric chuẩn: `acquisitions`, `contended_acquisitions`, `failed_attempts`. Chỉ spin cục bộ rồi mới cập nhật counter sau khi giữ lock (single writer), đồng bộ reader lock-free bằng seqlock (`stat_seq`).
  - Registry `MAX_REG_LOCKS = 192` bảo vệ bởi raw lock `reg_lock` (không tự instrument để tránh đệ quy), gán ID duy nhất phân biệt các lock trùng tên, hỗ trợ `unregister_lock()` khi giải phóng pipe động.
  - `LOCKSTAT_CTL_RESET` dùng cơ chế baseline-delta (`base_acq`, `base_cont`, `base_fail`) để tránh race với writer. Cờ `LOCKSTAT=0` tắt instrumentation ở compile-time (`-DLOCKSTAT_NO_INST`, giữ nguyên 7 trường trong `struct spinlock` ở `kernel/spinlock.h`).
  - `sys_lockstat` đọc từng chunk 8 lock (`LOCKSTAT_CHUNK = 8`) theo cursor ID tăng dần (`< cursor`) rồi thả `reg_lock` trước khi `copyout`.
  - CLI `user/lockstat.c` hỗ trợ `lockstat`, `--sort=acquires`, `--sort=contended`, `--raw` (TAB-delimited `ID\tNAME\tACQUIRES\tCONTENDED\tFAILED_SPINS`, kết hợp được với `--sort=acquires` / `delta`), `info`, `reset`, `delta [giây] [--raw]`, `enable`/`on`, `disable`/`off`, `-h`/`--help` và phím tắt `Ctrl-L` qua console interrupt.
- **Kiểm chứng:**
  - Trên `main` (`af11767`): `scripts/test_runner.sh` đạt **17/17 PASS** trên `CPUS=1` và `CPUS=4`; long-stress 30 chu kỳ (0 leak); benchmark 7 lượt/điểm tại `results/lockstat/bench/overhead_report.md`.
  - Sau hoàn thiện Tuần 8–9 (PR #5, bổ sung 2 test `--raw`, demo 5 bước gồm `usertests` và sửa `_in01_complete()`): `scripts/test_runner.sh --cpus 4` đạt **19/19 PASS** (gồm `LS01–LS08`, `BOUNDARY`, `CLI` gồm `--raw`, `Expected-Panic` và `IN01` tích hợp `kprof top` + `lockstat` + `bttest`). Các log đóng băng Tuần 8–9 lưu tại `results/week8/` và `results/week9/`.

### 3.4. Hồi quy xv6 & Tài liệu báo cáo
- **Hồi quy trên `main` (`results/integration/`):** `usertests -q` đạt `ALL TESTS PASSED` (đồng thời demo lock contention trên `proc`, `wait_lock`, `log`, `kmem`, ...); `grind` smoke 0 panic; `./test-xv6.py crash` OK.
- **Hồi quy & tài liệu `lockstat` Tuần 8–9 (`results/week8/`, `results/week9/`):** Full `usertests`, `usertests -q`, `usertests_lockstat.log`, `crash`, long-stress 30 chu kỳ `CPUS=1`/`CPUS=4` (0 slot leak), báo cáo, kịch bản demo 5 bước và Q&A `lockstat`.
- **Báo cáo cuối kỳ (local):** `progress/26103_FINAL_REPORT_Tu_Son_Viet.pdf` (15 trang) & `.docx`, sinh bởi `scripts/generate_final_docx_report.py`.
- **Tài liệu thuyết trình & Q&A:** `docs/presentation-guide.md`.

---

## 4. Lệnh kiểm chứng nhanh trên `main`

```bash
# 1. Clean build + kiểm tra ELF / .ksym (0 drift)
make clean && make -j4 kernel/kernel fs.img
make test-ksym

# 2. Chạy suite kprof (15/15 PASS)
python3 scripts/run_kprof_tests.py --cpus 1 --repeat 1 --logdir results/integration
python3 scripts/run_kprof_tests.py --cpus 4 --repeat 1 --logdir results/integration

# 3. Chạy suite lockstat + IN01 tích hợp 3 công cụ (19/19 PASS)
CPUS=4 ./scripts/test_runner.sh
CPUS=1 ./scripts/test_runner.sh
```

---

## 5. Nhật ký đồng bộ PR #5 (`feature/lockstat` Tuần 8–9 → `main`)

- **Backup tag Tuần 7 giữ nguyên:** `backup-week7-clean` → `6c63314` (cùng các tag `backup-week4/5/6-clean`).
- **Code cleanup & bugfix kernel/user trong PR #5:**
  - `kernel/defs.h`, `kernel/console.c`, `user/usys.pl`: bỏ khai báo/dòng trống thừa (`printf`, `extern printalllockstat`), chuẩn hóa comment `Ctrl-L`.
  - `kernel/spinlock.c`: đọc `proc[i].lock.acquisitions` bằng `__atomic_load_n`, bọc `#ifndef LOCKSTAT_NO_INST` trong `printalllockstat()`, dùng `%u` cho unsigned counters trong `printlockstat()`.
  - `user/lockstat.c`: kiểm tra biên `nd < MAX_LOCKS` ở nhánh `delta`, in `failed_attempts` bằng `%u`, bổ sung `--raw`, `--sort=contended`, `-h`/`--help`, trả exit code `1` với option lạ.
  - Xóa tệp thừa `llvm.sh` khỏi repository.
- **Test runner & CI (`scripts/test_runner.py`, `.github/workflows/lockstat_ci.yml`):**
  - Thêm `validate_raw_lockstat_output()` và 2 case `CLI: lockstat --raw`, `CLI: lockstat --raw --sort=acquires`.
  - Giữ fix `_in01_complete()` + `echo IN01_DONE` của Việt kết hợp với lệnh tích hợp 3 module `kprof top` + `locktest contention` + `lockstat` + `bttest` của `main`, kiểm tra đủ `CONTENTION_TEST: [PASS]`, `backtrace_validation_test: PASS`, `ksym_test: PASS` và `FAILED_SPINS` trước khi đóng QEMU.
  - Tích hợp bước demo `usertests` (`pipe1`, `forkfork`, `sharedfd`) + `lockstat` thành Step 3/5 trong `--demo`.
  - Giữ đường dẫn mặc định sau refactor (`dd7442f`) tại `results/lockstat/bench/` và `scripts/test_runner.sh`; cập nhật CI kiểm tra clean build cả `LOCKSTAT=0` và `LOCKSTAT=1`, artifact `lockstat-week8-ci-results`.
- **Tài liệu bổ sung của `lockstat`:** `docs/design.md`, `docs/api.md`, `results/week8/` (`lockstat_report_and_qa.md`, `usertests_lockstat.log`, `SHA256SUMS` mốc Tuần 8), `results/week9/` (`report_lockstat_viet.md`, `demo_script_viet.md`, `qa_lockstat_viet.md`, `demo_dryrun.log`).
