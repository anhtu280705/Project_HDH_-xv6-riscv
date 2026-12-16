# Báo cáo Tổng hợp Cuối kỳ, Kịch bản Demo & Bộ Q&A Kỹ thuật (`lockstat`)

- **Thành viên phụ trách:** Việt (`viet241129`, MSSV: `20233713`)
- **Nhánh:** `feature/lockstat` (PR `#1`, sao lưu Tuần 7 tại tag `backup-week7-clean` / `6c63314`)
- **Phạm vi module:** Lock Statistics (`lockstat`), Test Runner tự động (`test_runner.py` / `test_runner.sh`), Stress/Leak Automation và CI QEMU

---

## Phần A — Tổng hợp Kiến trúc & Số liệu Thực nghiệm (Tuần 6 – Tuần 8)

### 1. Tóm tắt kiến trúc đã đóng băng
1. **Per-lock counters trên `struct spinlock` (`kernel/spinlock.h`):** `stat_seq`, `acquisitions`, `contended_acquisitions`, `failed_attempts` cùng 3 mốc baseline `base_acq`, `base_cont`, `base_fail`.
2. **Registry hữu hạn 192 slot (`kernel/spinlock.c`):** `lock_registry[MAX_REG_LOCKS]` với `next_lock_id` bắt đầu từ `1` (bỏ qua `0`) để định danh duy nhất mọi instance spinlock kể cả khi trùng tên (`"pipe"`, `"proc"`, `"sleep lock"`). Tràn bảng không gây crash hay ghi vượt mảng mà tăng `reg_overflow_count` (`dropped`).
3. **Khóa bảo vệ nội bộ `reg_lock` không đệ quy:** Dùng raw test-and-set + `push_off()`/`pop_off()` trong `reg_acquire()`/`reg_release()`, không gọi qua `acquire()`/`release()` để triệt tiêu nguy cơ đệ quy instrumentation hoặc deadlock vòng.
4. **Chống Use-After-Free (`kernel/pipe.c`):** `pipealloc()` (nhánh lỗi) và `pipeclose()` (khi `readopen == 0 && writeopen == 0`) gọi `unregister_lock(&pi->lock)` trước `kfree((char *)pi)`, đồng bộ dưới `reg_lock` với mọi reader/reset.
5. **Lock-free Seqlock (`stat_seq`) & Chunked Copyout (`kernel/sysproc.c`):**
   - Trong `acquire()`, CPU chỉ cộng biến cục bộ `spins` khi spin; chỉ sau khi chiếm được lock mới công bố `stat_seq` lẻ (`__ATOMIC_SEQ_CST`), ghi counters (`__ATOMIC_RELAXED`) và đóng `stat_seq` chẵn (`__ATOMIC_RELEASE`).
   - `read_raw_counters()` đọc nhất quán theo seqlock (`__ATOMIC_ACQUIRE` + `__atomic_thread_fence(__ATOMIC_ACQUIRE)`).
   - `sys_lockstat()` đọc từng chunk `LOCKSTAT_CHUNK = 8` (256 bytes trên kernel stack), nhả `reg_lock` trước khi gọi `copyout()`.
6. **Điều khiển 2 tầng:** Compile-time (`LOCKSTAT=0` → `-DLOCKSTAT_NO_INST`) loại bỏ toàn bộ mã instrumentation và registry trong `kernel/spinlock.c` (giữ nguyên 7 trường trong `struct spinlock` tại `kernel/spinlock.h`); Runtime (`LOCKSTAT_CTL_ENABLE`/`DISABLE`) bật/tắt ghi đếm qua `lockstat_enabled`.
7. **Đầu ra & Giới hạn 32-bit:** CLI hỗ trợ xuất bảng hoặc `--raw` (TAB-delimited `ID\tNAME\tACQUIRES\tCONTENDED\tFAILED_SPINS`, hỗ trợ kết hợp `--sort=acquires`). Vì `user/printf.c` và `kernel/printk.c` đều hỗ trợ `%u`, mọi counter được in unsigned (không âm tại ngưỡng $2^{31}$, chỉ quay vòng ở $2^{32}$).

---

### 2. Tổng hợp kết quả kiểm thử (Tuần 6, Tuần 7, Tuần 8)

#### 2.1. Kiểm chứng chức năng & hồi quy

| Hạng mục | Cấu hình | Tuần 6 (`92c7c9e`) | Tuần 7 (`48aa15a`/`6c63314`) | Tuần 8 (Code Freeze) | Ghi chú / Nguồn log |
|---|---|---:|---:|---:|---|
| Clean build `LOCKSTAT=1` & `LOCKSTAT=0` | `-Wall -Werror` + `-Wextra` unused check | PASS | PASS | PASS | 0 lỗi, 0 warning trên cả 2 chế độ |
| Full Automated Suite (`BOUNDARY`, `LS01`–`LS08`, `Contention`, 7x `CLI` gồm `--raw`, `Expected-Panic`) | `CPUS=4` | 16/16 PASS | 16/16 PASS | **18/18 PASS** | [`results/week8/suite_cpus4.log`](suite_cpus4.log) |
| Full Automated Suite | `CPUS=1` | 16/16 PASS | 16/16 PASS | **18/18 PASS** | [`results/week8/suite_cpus1.log`](suite_cpus1.log) |
| Integration Hook `IN01` (`kprof` + `lockstat`) | `CPUS=1/4` | SKIP | SKIP | SKIP | `kprof` chưa merge vào `origin/main`; hook kèm `; echo IN01_DONE` sẵn trong `test_runner.py` |
| Stress đơn chu kỳ (10 boot QEMU) | `CPUS=4` & `CPUS=1` | 10/10 & 10/10 PASS | — | — | [`results/week6_stress/`](../week6_stress/) |
| Long-Stress đa chu kỳ (10 boot x 3 chu kỳ = 30 chu kỳ) | `CPUS=4` | — | 10/10 boots, 30/30 cycles, `leak=0` | 10/10 boots, 30/30 cycles, `leak=0` | [`results/week8/long_stress_cpus4.log`](long_stress_cpus4.log) |
| Long-Stress đa chu kỳ (10 boot x 3 chu kỳ = 30 chu kỳ) | `CPUS=1` | — | 10/10 boots, 30/30 cycles, `leak=0` | 10/10 boots, 30/30 cycles, `leak=0` | [`results/week8/long_stress_cpus1.log`](long_stress_cpus1.log) |
| Demo tự động (`--demo`, Tuần 8 gồm `usertests`) | `CPUS=4` | — | 4/4 STEPS PASS | **5/5 STEPS PASS** | [`results/week8/demo_output.log`](demo_output.log) |
| Demo `usertests -q` + `lockstat` (`CPUS=4`) | `CPUS=4` | — | — | `ALL TESTS PASSED` + contention `virtio_disk`/`proc`/`wait_lock` | [`results/week8/usertests_lockstat.log`](usertests_lockstat.log) |
| Hồi quy xv6 gốc full (`./test-xv6.py usertests`) | Mặc định | — | — | `ALL TESTS PASSED` | [`results/week8/usertests_full.log`](usertests_full.log) |
| Hồi quy xv6 gốc quick (`./test-xv6.py -q usertests`) | Mặc định | — | — | `ALL TESTS PASSED` | [`results/week8/usertests.log`](usertests.log) |
| Hồi quy crash/log/orphan (`./test-xv6.py crash`) | Mặc định | — | — | 3/3 `OK` | [`results/week8/crash.log`](crash.log) |

*(Phân loại 18 case trong suite Tuần 8: gồm **11** case oracle nội dung chặt [`BOUNDARY`, `LS01`–`LS08`, `Contention`, `Expected-Panic`], **2** case `CLI: lockstat --raw` và `--raw --sort=acquires` kiểm tra parser TAB & thứ tự sắp xếp, cùng **5** smoke check CLI cơ bản.)*

#### 2.2. Số liệu Overhead Benchmark (Tuần 7 — 7 lần đo xen kẽ/điểm)

Nguồn raw data: [`results/week7/overhead_report.md`](../week7/overhead_report.md) và [`results/week7/overhead_benchmark.log`](../week7/overhead_benchmark.log) (môi trường QEMU 9.0.2 TCG trên WSL2, `riscv64-linux-gnu-gcc 11.4.0`, đo bằng `time.perf_counter()` giữa `[BENCH_START]`–`[BENCH_END]` kèm warmup loại bỏ trước mỗi pha build).

| Nhóm Workload | Cấu hình | Wall Mean ± SD (ms) | Median (ms) | Overhead Mean vs Compile Base (`LOCKSTAT=0`) | Overhead Med vs Compile Base | Overhead Mean vs Runtime Off | Acquires / Contended / Snaps |
|---|---|---:|---:|---:|---:|---:|---|
| Light (`CPUS=1`, 8000 ops) | Compile Baseline (`LOCKSTAT=0`) | 1832.1 ± 34.2 | 1828.8 | 0.00% (base) | 0.00% (base) | — | 0 / 0 / 0 |
| Light (`CPUS=1`, 8000 ops) | Runtime Disabled (`CTL_DISABLE`) | 1805.9 ± 12.8 | 1800.8 | -1.43% | -1.53% | 0.00% | 0 / 0 / 0 |
| Light (`CPUS=1`, 8000 ops) | Lockstat Enabled (`CTL_ENABLE`) | 1859.4 ± 65.0 | 1849.0 | **+1.49%** | **+1.11%** | +2.96% | 1,151,312 / 0 / 0 |
| Light (`CPUS=4`, 8000 ops) | Compile Baseline (`LOCKSTAT=0`) | 1900.5 ± 34.7 | 1884.7 | 0.00% (base) | 0.00% (base) | — | 0 / 0 / 0 |
| Light (`CPUS=4`, 8000 ops) | Runtime Disabled (`CTL_DISABLE`) | 1829.2 ± 29.0 | 1820.7 | -3.76% | -3.39% | 0.00% | 0 / 0 / 0 |
| Light (`CPUS=4`, 8000 ops) | Lockstat Enabled (`CTL_ENABLE`) | 1910.8 ± 36.1 | 1909.2 | **+0.54%** | **+1.30%** | +4.46% | 1,153,987 / 36 / 0 |
| Contended (`CPUS=4`, 4x4000 ops) | Compile Baseline (`LOCKSTAT=0`) | 2280.6 ± 59.6 | 2271.2 | 0.00% (base) | 0.00% (base) | — | 0 / 0 / 0 |
| Contended (`CPUS=4`, 4x4000 ops) | Runtime Disabled (`CTL_DISABLE`) | 2151.3 ± 93.1 | 2129.6 | -5.67% | -6.23% | 0.00% | 0 / 0 / 0 |
| Contended (`CPUS=4`, 4x4000 ops) | Lockstat Enabled (`CTL_ENABLE`) | 2253.8 ± 72.1 | 2226.2 | **-1.17%** | **-1.98%** | **+4.76%** | 2,839,863 / 3,755 / 0 |
| Contended (`CPUS=4`, 4x4000 ops) | Lockstat + Periodic Reader | 2237.5 ± 53.2 | 2237.9 | **-1.89%** | **-1.46%** | **+4.00%** | 2,843,611 / 3,795 / 168 |

#### 2.3. Phân tích sai số QEMU TCG và cách diễn giải
- **Vì sao có giá trị âm nhẹ (-1.17% đến -5.67%) khi so giữa 2 binary khác nhau (`LOCKSTAT=0` vs `LOCKSTAT=1`)?**
  1. Cần nêu đúng về mặt kỹ thuật: `kernel/spinlock.h` **vẫn giữ nguyên 7 trường thống kê** (+28 bytes/`struct spinlock`) ở cả hai cấu hình để bảo toàn bố cục cấu trúc dữ liệu (do đó `LOCKSTAT=0` khác binary stock xv6 `4ded343`), còn `-DLOCKSTAT_NO_INST` chỉ loại bỏ thân mã instrumentation trong `kernel/spinlock.c`, khiến code path `acquire()` ngắn hơn, làm thay đổi kích thước mã máy/alignment hàm và cách QEMU TCG sinh/lưu các Translation Block (TB) trên host.
  2. QEMU TCG giả lập 4 hart RISC-V bằng các luồng trên host WSL2 Linux nên chịu dao động bộ lập lịch host (`SD ~ 29–93 ms`, tương đương ~1.5%–4.3% tổng thời gian chạy ~2 giây).
- **Ý nghĩa thật của phép đo (đo ở Tuần 7 trên commit `92c7c9e`):**
  - Khi so sánh **trên cùng một binary `LOCKSTAT=1`** (loại bỏ khác biệt layout binary), chi phí bật `lockstat` so với `CTL_DISABLE` là **+2.96%** (Light `CPUS=1`), **+4.46%** (Light `CPUS=4`), và **+4.76%** (Contended `CPUS=4` với ~2.84 triệu lượt `acquire`).
  - Luồng đọc `sys_lockstat()` định kỳ (~168 snapshot/lượt) không làm chậm rõ rệt worker (chênh lệch nằm hoàn toàn trong biên nhiễu chuẩn SD ±53–72 ms), chứng tỏ thiết kế seqlock không khóa và `LOCKSTAT_CHUNK = 8` đạt hiệu quả tốt.

---

## Phần B — Kịch bản Trình bày Demo Bảo vệ (Phần `lockstat`)

Thời lượng mục tiêu cho phần `lockstat` trong buổi demo 20 phút của nhóm: **~6 phút 30 giây** (kết hợp chạy tự động và giải thích trực quan).

### Demo tự động 5 bước khép kín (`--demo`)
```bash
./test_runner.sh --cpus 4 --demo --log results/week9/demo_live.log
```
Lệnh chạy trong ~42 giây (trên kernel đã build) và trình diễn đủ 5 bước có timeout bảo vệ:
1. **Bước 1 (`lockstat info`, `lockstat reset`):** Chỉ ra kernel boot có `active=156`, `capacity=192`, `dropped=0`, `enabled=1`, sau đó đặt baseline logic về `0`.
2. **Bước 2 (`locktest contention --cpus=4` → `lockstat --sort=acquires` → `lockstat`):** Chỉ ra bảng xếp hạng theo số lượt lấy lock khác với bảng xếp hạng theo điểm nóng tranh chấp (`CONTENDED` / `FAILED_SPINS`).
3. **Bước 3 (`lockstat reset` → `usertests pipe1; usertests forkfork; usertests sharedfd` → `lockstat --sort=acquires` → `lockstat`):** Chứng minh lock contention thực tế khi chạy `usertests` trên `CPUS=4` — `virtio_disk` (`1,420` contended), `proc` (`388` contended) và `wait_lock` (`327` contended) nổi bật lên đầu bảng (bản mở rộng `usertests -q` lưu tại [`results/week8/usertests_lockstat.log`](usertests_lockstat.log)).
4. **Bước 4 (`locktest pulse 12 30 &; lockstat delta 1`):** Minh họa đo động 10 ticks khi workload đang chạy ngầm — `pipe` (`id=235`) đứng đầu bảng với `3,535` `CONTENDED` và `7,088,920` `FAILED_SPINS`.
5. **Bước 5 (`locktest ls06` & `locktest ls08`):** Chứng minh đọc 150 snapshot song song không hỏng record (`0 corruptions`), và lấp đầy bảng 192 slot ghi nhận `dropped=0->6` mà không crash, sau khi giải phóng pipe thì slot được tái sử dụng (`leak=0`).

### Thao tác tương tác tùy chọn trong `make qemu CPUS=4`
Có thể gõ `lockstat --raw --sort=acquires` để minh họa định dạng TAB-delimited ổn định cho script, hoặc nhấn `Ctrl-L` ngay trên terminal QEMU để trình diễn `printalllockstat()` ở interrupt context.

### Checklist chạy nhanh cho hội đồng thấy độ tin cậy
```bash
CPUS=4 ./test_runner.sh    # 18/18 PASS (~20s)
sha256sum -c results/week8/SHA256SUMS
```

---

## Phần C — Bộ Câu hỏi Q&A Kỹ thuật Chuyên sâu (`lockstat`)

### 1. Tại sao không dùng `struct spinlock` bình thường để bảo vệ `lock_registry`, mà phải tự viết `reg_lock`?
- **Trả lời:** Nếu dùng `acquire(&reg_lock)` thông thường, bản thân thao tác lấy `reg_lock` sẽ lại gọi phần instrumentation của `acquire()`, ghi vào bộ đếm hoặc cần thao tác trên lock đang giữ — dễ gây đệ quy hoặc vi phạm nguyên tắc "không giữ lock thống kê qua đường tự instrument" (Mục 6.1 `AGENTS.md`). `reg_acquire()` / `reg_release()` chỉ gọi `push_off()` + `__sync_lock_test_and_set` / `__atomic_store_n(..., __ATOMIC_RELEASE)` + `pop_off()`, tách biệt hoàn toàn với đường `acquire()` được đo.

### 2. Khi nhiều CPU tranh chấp cùng một lock, cập nhật counters có bị race hoặc làm nghẽn cache line không?
- **Trả lời:** Không, vì 2 lý do:
  1. Trong lúc chờ vòng `while (__sync_lock_test_and_set(&lk->locked, 1) != 0)`, CPU **chỉ tăng biến cục bộ trên stack** (`spins`, `contended`), không hề ghi vào vùng nhớ dùng chung của `lk`.
  2. Chỉ sau khi `test_and_set` trả `0` (CPU hiện tại đã độc quyền giữ `lk` và đã tắt interrupt qua `push_off()`), CPU mới ghi vào `lk->acquisitions`, `lk->contended_acquisitions`, `lk->failed_attempts`. Vì tại một thời điểm chỉ có tối đa 1 holder, giữa các writer không có race.

### 3. Tại sao lại cần `stat_seq` (seqlock) nếu mỗi lock tại một thời điểm chỉ có 1 holder ghi?
- **Trả lời:** Không có race giữa *writer với writer*, nhưng có race giữa **writer** (CPU đang ở cuối `acquire()` cập nhật lần lượt 3 trường `acquisitions`, `contended_acquisitions`, `failed_attempts`) và **snapshot reader** (`sys_lockstat()` / `printlockstat()`). Nếu không có seqlock, reader có thể đọc thấy `contended_acquisitions` mới nhưng `acquisitions` cũ → vi phạm bất biến `contended <= acquisitions` (torn read). `stat_seq` đánh dấu số lẻ (`__ATOMIC_SEQ_CST`) trước khi ghi 3 counter và đóng số chẵn (`__ATOMIC_RELEASE`) sau khi ghi xong; reader kiểm tra `s1 == s2` và chẵn cùng `__ATOMIC_ACQUIRE` fence nên luôn lấy được bộ 3 giá trị nhất quán của một thời điểm.

### 4. Reader giữ `reg_lock` trong khi quay vòng chờ `stat_seq` chẵn (`s1 & 1`) — liệu có thể xảy ra deadlock không?
- **Trả lời:** Không thể deadlock. Writer chỉ đặt `stat_seq` thành lẻ sau khi đã chiếm được `lk` (không giữ `reg_lock`, đã tắt interrupt `push_off()`), và chỉ cần vài lệnh atomic store để đưa `stat_seq` lên chẵn mà **không bao giờ** yêu cầu `reg_lock`. Ngược lại, các hàm giữ `reg_lock` (`initlock`, `unregister_lock`, `lockstat_read_chunk`, `lockstat_reset`) không bao giờ đi chiếm `lk`. Vì đồ thị chờ lock là một chiều (acyclic), deadlock không thể xảy ra.

### 5. Làm sao tránh Use-After-Free (UAF) khi một `pipe` bị giải phóng trong lúc `lockstat` đang đọc snapshot?
- **Trả lời:** Spinlock động duy nhất trong kernel xv6 hiện tại nằm trong `struct pipe`. Trong `kernel/pipe.c`, cả nhánh lỗi của `pipealloc()` và nhánh giải phóng của `pipeclose()` (ngay sau `release(&pi->lock)`) đều gọi `unregister_lock(&pi->lock)` **trước** `kfree((char *)pi)`. Do `unregister_lock()` giữ `reg_lock` để xóa `lk` khỏi `lock_registry`, còn `lockstat_read_chunk()` và `lockstat_reset()` chỉ truy cập `lk` khi đang giữ `reg_lock`, không có chuyện `kfree` chạy song song khi con trỏ `lk` còn tồn tại trong bảng.

### 6. Tại sao `sys_lockstat()` không `copyout()` trực tiếp khi đang giữ `reg_lock` hoặc đưa mảng `192` phần tử lên kernel stack?
- **Trả lời:**
  1. `192 * 32 bytes = 6144 bytes` lớn hơn cả kernel stack 1 trang (4096 bytes) của mỗi tiến trình trong xv6 → sẽ gây tràn kernel stack ngay lập tức.
  2. Giữ spinlock `reg_lock` qua `copyout()` vi phạm invariant của xv6 (nếu `copyout()` gặp lazy page fault / `vmfault` gọi `kalloc()` → lấy `kmem.lock` hoặc lỗi giữ lock lâu). Vì vậy `sys_lockstat()` đọc từng đợt nhỏ `LOCKSTAT_CHUNK = 8` phần tử (`256 bytes`), **nhả `reg_lock`**, rồi mới `copyout()`. (Lưu ý: nếu một lock động tái sử dụng slot `< cursor` giữa hai chunk thì lock mới đó chưa có mặt trong snapshot đang đọc dở mà sẽ xuất hiện ở lần gọi tiếp theo.)

### 7. Tại sao `lockstat_reset()` dùng cơ chế baseline (`base_acq`, `base_cont`, `base_fail`) thay vì gán `lk->acquisitions = 0`?
- **Trả lời:** Gán `0` trực tiếp vào `lk->acquisitions` sẽ xung đột ghi với CPU đang giữ `lk` ở cuối hàm `acquire()` (dẫn tới mất dữ liệu hoặc phá vỡ `stat_seq` single-writer invariant). Bằng cách giữ nguyên raw counters của `acquire()` và chỉ cập nhật `base_*` dưới `reg_lock` bằng giá trị đọc qua seqlock, reset vừa an toàn khi nhiều CPU đang chạy (`LS07` Part C), vừa cho phép `lockstat delta` tính hiệu snapshot không cần đụng vào trạng thái chung. (Phép trừ không dấu `acq - base_acq` cũng an toàn theo modulo $2^{32}$).

### 8. `FAILED_SPINS` (`failed_attempts`) có tương đương thời gian chờ (nanoseconds / CPU cycles) không?
- **Trả lời:** Không. `failed_attempts` chỉ là **tổng số vòng lặp `__sync_lock_test_and_set` trả về khác `0`**. Số vòng lặp này phụ thuộc tốc độ bộ nhớ, xung nhịp, và đặc biệt là cách QEMU TCG dịch khối lệnh nên không thể quy đổi trực tiếp sang nanoseconds hay CPU cycles. Muốn đo thời gian chờ thực sự cần đọc bộ đếm `rdtime` / `cycle` và phân tích thêm overhead đọc CSR trong critical path.

### 9. `lockstat` có đo `struct sleeplock` không? Khi đọc cột `sleep lock` trên CLI thấy gì?
- **Trả lời:** Mỗi `struct sleeplock` trong xv6 (gắn ở `bcache.buf` và `itable.inode`) chứa một spinlock nội bộ `lk->lk` tên `"sleep lock"` để bảo vệ trường `locked`/`pid`. `lockstat` đo chính xác các lượt `acquire(&lk->lk)` trên spinlock nội bộ đó, nhưng **không** tính thời gian tiến trình đi `sleep()` chờ `sleeplock` vào `contended_acquisitions` hay `failed_attempts`. Nếu muốn đo sleep contention, cần instrument trực tiếp `acquiresleep()`/`releasesleep()`.

### 10. Chuyện gì xảy ra nếu có hơn 192 spinlock cùng tồn tại (tràn bảng `lock_registry`)?
- **Trả lời:** Khi tất cả 192 slot trong `lock_registry` đã đầy, `initlock()` không ghi đè slot cũ hay vượt mảng; nó chỉ tăng biến `reg_overflow_count` (xem qua `lockstat info` trường `dropped` hoặc `LOCKSTAT_CTL_DROPPED`). Lock thứ 193 trở đi vẫn `initlock`/`acquire`/`release` bình thường, chỉ không được thống kê cho đến khi có slot trống nhờ `unregister_lock()` (`LS08` kiểm chứng đúng kịch bản này).

### 11. Khác biệt giữa tắt bằng `LOCKSTAT=0` (compile-time) và `lockstat disable` (runtime) là gì?
- **Trả lời:**
  - `LOCKSTAT=0` (`-DLOCKSTAT_NO_INST`): Cắt bỏ toàn bộ logic đếm, seqlock và registry trong `kernel/spinlock.c` tại lúc biên dịch (trong khi `struct spinlock` ở `kernel/spinlock.h` vẫn giữ 7 trường thống kê +28 bytes để bảo toàn kích thước cấu trúc dữ liệu, nên không giống hoàn toàn stock xv6 `4ded343`). Dùng làm Compile Baseline cùng kiến trúc cấu trúc dữ liệu khi benchmark. Khi build chế độ này, `LOCKSTAT_CTL_ENABLE` trả về `-1`.
  - `lockstat disable` (`LOCKSTAT_CTL_DISABLE`): Giữ nguyên `lock_registry` (để không làm mất theo dõi vòng đời lock khi bật lại), còn trong `acquire()` chỉ thực hiện 1 lệnh atomic load relaxed kiểm tra `lockstat_enabled == 0` rồi bỏ qua phần cập nhật `stat_seq` và counters. Chênh lệch trên cùng binary giữa `CTL_ENABLE` và `CTL_DISABLE` giúp tách riêng chi phí cập nhật seqlock/counters (~2.96%–4.76%) khỏi khác biệt layout binary của QEMU TCG.

### 12. Tại sao trên `CPUS=1`, `LS03` không bắt buộc `contended > 0`, còn `CPUS=4` lại bắt buộc?
- **Trả lời:** Trong `acquire(lk)`, `push_off()` tắt toàn bộ ngắt trên CPU hiện tại trước khi thử khóa. Trên hệ thống `CPUS=1`, chỉ có duy nhất 1 hart thực thi: một tiến trình đã gọi `acquire()` thì không bị timer preempt giữa đường giữ lock, và các tiến trình khác cũng không thể chạy song song trên hart thứ hai để cùng tranh lock. Vì vậy spinlock contention trên `CPUS=1` bằng `0` (trừ trường hợp deadlock bug `holding(lk)` gây panic). Ngược lại trên `CPUS=4`, 4 hart cùng chạy song song truy cập chung `pipe` và `kmem.lock` nên bắt buộc sinh `contended > 0` và `failed_attempts > 0`.
