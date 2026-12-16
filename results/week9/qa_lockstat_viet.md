# Bộ Q&A Phản biện Kỹ thuật — Module `lockstat` (Việt)

Tài liệu trả lời súc tích, đi thẳng vào mã nguồn và cơ chế kernel cho 4 nhóm câu hỏi bắt buộc trong buổi Demo & Q&A Tuần 9.

---

## Nhóm 1: Invariants (Bất biến hệ thống)

### Q1.1. Làm sao bảo đảm bất biến `0 <= contended_acquisitions <= acquisitions` và `failed_attempts >= contended_acquisitions`?
- **Trả lời nhanh:** Mỗi lượt `acquire()` chỉ tăng `acquisitions` đúng `1`; `contended_acquisitions` chỉ tăng `1` khi có ít nhất một lần test-and-set thất bại (`spins >= 1`), và mọi phép cộng vào bộ đếm chỉ xảy ra **sau** khi CPU đã chiếm độc quyền khóa, bên trong một cặp `stat_seq` lẻ→chẵn.
- **Chi tiết kỹ thuật (`kernel/spinlock.c`):**
  - Trong vòng `while (__sync_lock_test_and_set(&lk->locked, 1) != 0)`, CPU chỉ cập nhật biến cục bộ trên stack `spins++` và `contended = 1`.
  - Khi `contended == 0` thì `spins == 0`; khi `contended == 1` thì `spins >= 1`.
  - Do bộ đếm được cập nhật sau `__sync_synchronize()` (chỉ có 1 holder duy nhất trước khi `release()`) và reader đọc trọn bộ 3 trường trong một vòng seqlock nhất quán, không bao giờ xảy ra torn read làm `contended > acquisitions` hay `failed < contended`.
  - Khi `lockstat_reset()` đặt mốc `base_*`, cả 3 mốc đều đọc từ cùng một lần `read_raw_counters()` nên phép hiệu `acq - base_acq`, `cont - base_cont`, `fail - base_fail` vẫn bảo toàn hai bất biến trên.

### Q1.2. Cơ chế Seqlock `stat_seq` (lẻ→chẵn) hoạt động ra sao và có thể gây deadlock với `reg_lock` không?
- **Trả lời nhanh:** Writer mở `stat_seq` lên số lẻ bằng `__ATOMIC_SEQ_CST`, ghi 3 counter, rồi đóng lên số chẵn bằng `__ATOMIC_RELEASE`; reader đọc từ số chẵn và kiểm tra `s1 == s2` cùng `__atomic_thread_fence(__ATOMIC_ACQUIRE)`. Reader không bao giờ deadlock với writer vì đồ thị chờ khóa là một chiều.
- **Chi tiết kỹ thuật (`kernel/spinlock.c`):**
  - **Writer (`acquire()`):** `seq` (chẵn) → `stat_seq = seq + 1` (`__ATOMIC_SEQ_CST`, chặn việc counter bị compiler/CPU đẩy lên ghi trước lúc đánh dấu lẻ) → ghi `acquisitions`, `contended_acquisitions`, `failed_attempts` (`__ATOMIC_RELAXED`) → `stat_seq = seq + 2` (`__ATOMIC_RELEASE`).
  - **Reader (`read_raw_counters()`):** Đọc `s1 = __atomic_load_n(&lk->stat_seq, __ATOMIC_ACQUIRE)` (bỏ qua nếu `s1 & 1`) → đọc 3 counter → `__atomic_thread_fence(__ATOMIC_ACQUIRE)` → đọc `s2`. Nếu `s1 != s2 || (s1 & 1)`, lặp lại.
  - **Chứng minh không deadlock:** Writer đang cập nhật `stat_seq` đã chiếm xong `lk`, đã tắt ngắt (`push_off()`), chỉ còn vài lệnh store thanh ghi và **không bao giờ** yêu cầu `reg_lock`. Ngược lại, mọi hàm giữ `reg_lock` (`lockstat_read_chunk`, `lockstat_reset`, `initlock`, `unregister_lock`) **không bao giờ** gọi `acquire(lk)`. Chu trình chờ không tồn tại.

### Q1.3. Làm sao bảo đảm `reg_active_count` không rò rỉ và `reg_lock` không tự instrument (gây đệ quy)?
- **Trả lời nhanh:** `reg_lock` dùng raw test-and-set + `push_off()`/`pop_off()` tách biệt hoàn toàn khỏi `acquire()`/`release()`. Mọi spinlock động duy nhất (`struct pipe`) đều gọi `unregister_lock(&pi->lock)` trước `kfree()`.
- **Chi tiết kỹ thuật (`kernel/spinlock.c`, `kernel/pipe.c`):**
  - `reg_acquire()` / `reg_release()` thao tác trực tiếp trên biến tĩnh `static uint reg_lock = 0`, không ghi nhận `acquisitions`, không động vào `lock_registry`.
  - 155 lock tĩnh tồn tại suốt vòng đời kernel; spinlock động trong `struct pipe` được hủy đăng ký ở cả đường lỗi `pipealloc()` (`bad:`) và đường đóng bình thường `pipeclose()` (khi `readopen == 0 && writeopen == 0`, ngay sau `release(&pi->lock)`). `unregister_lock()` giữ `reg_lock`, xóa `lk = 0`, `id = 0` và giảm `reg_active_count`.

### Q1.4. Vì sao `sys_lockstat()` phải đọc theo chunk 8 phần tử và nhả `reg_lock` trước `copyout()`, còn `lockstat_reset()` lại dùng `base_*` thay vì gán `0`?
- **Trả lời nhanh:** (1) Mảng 192 `struct lockstat` tốn `6,144 bytes` > kernel stack `4,096 bytes` và giữ spinlock qua `copyout()` vi phạm luật khóa của xv6; (2) Gán `0` trực tiếp vào raw counter sẽ race với writer đang giữ `lk`.
- **Chi tiết kỹ thuật (`kernel/sysproc.c`, `kernel/spinlock.c`):**
  - `sys_lockstat()` dùng buffer `chunk[LOCKSTAT_CHUNK]` với `LOCKSTAT_CHUNK = 8` (`256 bytes` trên stack), gọi `lockstat_read_chunk()` giữ `reg_lock`, trả `reg_lock`, rồi mới gọi `copyout()`.
  - **Hành vi *chunked cursor* khi bảng biến động:** `lockstat_read_chunk()` duyệt theo chỉ số `cursor` tăng dần từ `0` đến `MAX_REG_LOCKS - 1`. Nếu giữa hai chunk (khi `reg_lock` đang nhả để `copyout()`), một `pipe` ở vị trí `< cursor` bị `unregister_lock()` và một `pipe` mới tái sử dụng đúng slot `< cursor` đó, thì lock mới sẽ chưa xuất hiện trong lượt snapshot đang đọc dở (sẽ thấy ở lần gọi tiếp theo).
  - `lockstat_reset()` giữ `reg_lock`, gọi `read_raw_counters()` và lưu vào `base_acq`, `base_cont`, `base_fail` mà không sửa trường ghi của `acquire()`. Phép trừ unsigned `acq - lk->base_acq` cũng an toàn qua biên tràn `2^32`.
  - **In số unsigned và giới hạn 32-bit:** Do cả `user/printf.c` và `kernel/printk.c` đều hỗ trợ `%u`, `lockstat` CLI (kể cả chế độ `--raw` phân tách bằng TAB để bảo toàn tên `"sleep lock"`) và `printlockstat()` dùng `%u` tránh hiển thị số âm tại ngưỡng $2^{31}$; sau thời gian tranh chấp cực dài vượt $2^{32}$ lượt spin hoặc acquire, bộ đếm 32-bit sẽ quay vòng modulo $2^{32}$.

---

## Nhóm 2: Trade-offs (Đánh đổi thiết kế)

### Q2.1. Tại sao dùng bảng tĩnh `MAX_REG_LOCKS = 192` và đếm `dropped`, thay vì cấp phát động (`kalloc`)?
- **Trả lời nhanh:** Cấp phát động trong `initlock()` có thể kéo theo `kalloc()` → `acquire(&kmem.lock)` ngay bên trong tầng đồng bộ (nguy cơ đệ quy khóa hoặc thất bại khi hết trang lúc boot/interrupt). Bảng tĩnh cố định `192` bảo đảm O(1) không gian, an toàn mọi ngữ cảnh, còn tràn bảng được báo minh bạch qua `dropped`.
- **Chi tiết đánh đổi:**
  - Chọn `192` vừa chứa thoải mái `155` lock tĩnh lúc boot + ~`37` slot cho pipe động (shell rảnh dùng `156/192`), vừa đủ nhỏ để bài kiểm thử `LS08` lấp đầy toàn bảng trong giới hạn `NOFILE=16` và `NPROC=64` của xv6 mà không cần mở hàng nghìn file.
  - **Đánh đổi:** Khi đồng thời tồn tại hơn `192` spinlock, lock thứ 193 trở đi vẫn khóa/mở bình thường nhưng không xuất hiện trong bảng thống kê cho đến khi có `unregister_lock()` giải phóng slot; số lần lỡ đăng ký ghi nhận vào `reg_overflow_count` (`LOCKSTAT_CTL_DROPPED`).

### Q2.2. Tại sao chọn `seqlock` cho reader lock-free dù phải trả chi phí memory fence trên đường nóng `acquire()`?
- **Trả lời nhanh:** Để thao tác đọc `sys_lockstat()` không phải đi chiếm từng spinlock hệ thống (gây tranh chấp thêm lên `kmem.lock`/`pipe.lock` và nguy cơ deadlock thứ tự khóa), đổi lấy chi phí 2 lệnh store atomic (`__ATOMIC_SEQ_CST` và `__ATOMIC_RELEASE`) mỗi lần `acquire()`.
- **Chi tiết đánh đổi:**
  - Chi phí thực tế đã được đo định lượng trên cùng binary `LOCKSTAT=1` (`CTL_ENABLE` vs `CTL_DISABLE`): **+2.96%** (Light `CPUS=1`), **+4.46%** (Light `CPUS=4`) và **+4.76%** (Contended `CPUS=4` với ~2.84 triệu lượt acquire); đồng thời khi thêm luồng reader đọc ~`168` snapshot/lượt, thời gian thực thi không tăng ngoài nhiễu chuẩn (`SD ±53–72 ms`).
  - **Đánh đổi:** Do `sys_lockstat()` đọc từng chunk `8` phần tử và nhả `reg_lock` giữa các chunk để `copyout()`, mỗi bản ghi lock nhất quán tuyệt đối (per-lock atomic), nhưng giữa các lock ở các chunk khác nhau trong một snapshot có độ lệch thời điểm nhẹ (*global approximate*), và nếu một lock động tái sử dụng slot có chỉ số `< cursor` giữa hai chunk thì lock mới đó chưa có mặt trong snapshot đang đọc dở.

### Q2.3. Tại sao đo `failed_attempts` thay vì đo nanoseconds/cycles thật, và phép đo hiệu năng trên QEMU TCG có giới hạn gì?
- **Trả lời nhanh:** Đếm `spins` trên biến stack trong vòng chờ hầu như miễn phí khi không tranh chấp và không phải đọc CSR `rdtime`/`cycle` trong critical path, nhưng **không** tương đương thời gian thực. Ngoài ra QEMU TCG trên host WSL2 có nhiễu lập lịch và Translation Block cache.
- **Chi tiết đánh đổi:**
  - Trên QEMU TCG, so sánh hai binary khác nhau (`LOCKSTAT=0` vs `LOCKSTAT=1`) cho kết quả âm nhẹ `-1.17%` đến `-5.67%`. Cần giải thích đúng bản chất: `kernel/spinlock.h` **vẫn giữ nguyên 7 trường thống kê** (+28 bytes/`struct spinlock`) ở cả hai cấu hình để bảo toàn bố cục cấu trúc dữ liệu (nên `LOCKSTAT=0` không giống hoàn toàn stock xv6 `4ded343`), còn cờ `-DLOCKSTAT_NO_INST` chỉ loại bỏ phần thân mã instrumentation trong `kernel/spinlock.c`, làm ngắn code path `acquire()` và thay đổi địa chỉ/alignment mã máy cũng như cách QEMU TCG sinh/lưu Translation Block, cộng thêm dao động scheduler host (`SD = 12.8–93.1 ms`).
  - Do đó, thiết kế tách thêm công tắc runtime `LOCKSTAT_CTL_ENABLE`/`DISABLE` trên **cùng một binary `LOCKSTAT=1`** để đo được chi phí thực sự của seqlock/counters (`+2.96%` đến `+4.76%`), đồng thời tuân thủ quy tắc không quy đổi `failed_attempts` ra nanoseconds hay CPU cycles. Số liệu 70 lượt benchmark (`results/week7/overhead_report.md`) được đo trên commit `92c7c9e`.

### Q2.4. Tại sao `lockstat` hiện cả `"sleep lock"` nhưng lại không đo thời gian tiến trình ngủ chờ `struct sleeplock`?
- **Trả lời nhanh:** Mỗi `struct sleeplock` của `bcache` và `itable` dùng một `struct spinlock lk` nội bộ tên `"sleep lock"` để bảo vệ trường `locked`/`pid`, nên `lockstat` tự nhiên đo spinlock nội bộ đó, còn phần `sleep()` thuộc scheduler nằm ngoài phạm vi spinlock đã chốt.
- **Chi tiết:** Muốn đo thời gian chờ ngủ cần instrument riêng `acquiresleep()` / `releasesleep()` và đối chiếu ticks/timestamp, nằm ngoài phạm vi core spinlock statistics của đề tài 3.

---

## Nhóm 3: Lỗi thực tế từng gặp & Cách sửa

### Q3.1. Lỗi 1: Boot xv6 đã tốn 155 lock (> giới hạn 128 cũ)
- **Hiện tượng:** Ở bản prototype Tuần 3 (`4a79e16`), `MAX_REG_LOCKS` được đặt bằng `128`. Nhưng ngay khi kernel xv6 khởi động (`NPROC=64`, `NBUF=30`, `NINODE=50`), kernel gọi `initlock()` cho đúng **155** spinlock tĩnh (`cons`, `pr`, `kmem`, `nextpid`, `wait_lock`, `64` `proc`, `time`, `bcache`, `30` `sleep lock` buffer, `itable`, `50` `sleep lock` inode, `ftable`, `log`, `virtio_disk`). Bảng 128 slot đầy ngay lúc boot nên 27 lock cuối và toàn bộ `pipe` động không được theo dõi.
- **Cách sửa:** Ở Tuần 6 (`92c7c9e`), nâng `MAX_REG_LOCKS` lên `192` (đủ 155 lock tĩnh + ~37 slot cho pipe động, lúc shell rảnh thường ở mức `156/192`), bổ sung tái sử dụng slot trống và bộ đếm `reg_overflow_count` (`dropped`) để quan sát tràn bảng.

### Q3.2. Lỗi 2: Nguy cơ race và Use-After-Free (UAF) khi giải phóng pipe (`pipeclose()`)
- **Hiện tượng:** Ban đầu `lock_registry` chỉ lưu con trỏ `struct spinlock *` trong `initlock()` mà không xóa khi `struct pipe` bị giải phóng. Khi `pipeclose()` gọi `kfree((char *)pi)`, con trỏ `&pi->lock` vẫn nằm trong bảng toàn cục; nếu `sys_lockstat()` đọc sau khi trang nhớ đã cấp phát cho đối tượng khác sẽ đọc nhầm dữ liệu (*Use-After-Free*) và làm cạn kiệt slot registry.
- **Cách sửa:** Ở Tuần 5 (`f2ce04b`), gọi `unregister_lock(&pi->lock)` **trước** `kfree((char *)pi)` tại cả `pipeclose()` (ngay sau `release(&pi->lock)` khi `readopen == 0 && writeopen == 0`) và nhánh lỗi `bad:` của `pipealloc()`. Sau đó ở Tuần 6 (`92c7c9e`), bảo vệ cả `unregister_lock()` và reader/reset dưới cùng khóa `reg_lock` để loại bỏ race condition giữa giải phóng và snapshot.

### Q3.3. Lỗi 3: Nguy cơ lệch cặp `stat_seq` khi bật/tắt `lockstat` ở runtime
- **Hiện tượng:** Khi bổ sung `LOCKSTAT_CTL_ENABLE`/`DISABLE` ở Tuần 7 (`48aa15a`), nếu hàm `acquire()` đọc trực tiếp biến toàn cục `lockstat_enabled` ở nhiều vị trí (ví dụ: đọc ở vòng `while`, rồi đọc lại trước `seq + 1` và trước `seq + 2`), một lệnh `lockstat disable` từ CPU khác có thể xen vào giữa làm `stat_seq` bị nâng lên số lẻ mà không đóng về chẵn (khiến reader treo vô hạn trong `read_raw_counters()`) hoặc ghi `contended = 1` trong khi `spins = 0`.
- **Cách sửa (`kernel/spinlock.c`):** Nạp trạng thái một lần duy nhất vào biến cục bộ `int track = __atomic_load_n(&lockstat_enabled, __ATOMIC_RELAXED);` ở đầu `acquire()`, và dùng chung cờ `track` đó cho cả vòng lặp đếm `spins` lẫn trọn khối cập nhật `stat_seq` lẻ→chẵn.

### Q3.4. Lỗi 4: Lỗi `-Werror=unused-but-set-variable` trên CI macOS / compiler kiểm tra nghiêm ngặt
- **Hiện tượng:** Trong `user/locktest.c` (`run_bench()`, commit `48aa15a`), biến `sink` trong workload `contended` chỉ được cộng dồn (`sink += ...`) để tránh trình biên dịch tối ưu bỏ lời gọi hệ thống nhưng chưa đọc ra, và biến đếm vòng `iter`/`snaps` ở worker `reader` tăng nhưng ít dùng; với toolchain khắt khe hơn (như `riscv64-elf-gcc` trên CI macOS hoặc kiểm tra `-Wall -Wextra -Werror -Wunused-but-set-variable`) sẽ gãy build.
- **Cách sửa:** Commit `6c63314` dùng `(sink & 1) ? 'D' : 'd'` làm ký tự ghi vào `done_p[1]` và hợp nhất `iter`/`snaps` thành `for (uint snaps = 1;; snaps++)`. Ở Tuần 8 rà soát thêm toàn bộ kernel/user với cờ `-Wall -Wextra -Werror -Wunused-but-set-variable -Wunused-variable -Wunused-function` cho cả `LOCKSTAT=1` và `LOCKSTAT=0` (`kernel/spinlock.c`, `kernel/console.c`, `kernel/defs.h`).

### Q3.5. Lỗi 5: Độ trễ và xử lý tín hiệu trong test `crash` & Expected-Panic trên QEMU
- **Hiện tượng:** Ở `test-xv6.py`, hàm `crash_log()` chỉ ngủ cứng `time.sleep(1)` rồi gửi `logstress` và `time.sleep(2)` rồi gọi `SIGKILL` QEMU (`q.crash()`); nếu QEMU TCG khởi động chậm hoặc `logstress` chưa kịp ghi transaction ra on-disk log trước lúc bị kill, `recover_log()` sẽ không thấy `^recovering` (đó là lý do `test_log()` trong `test-xv6.py` phải thử lặp tới 20 lần). Tương tự ở `test_runner.py` (Tuần 4–5, các commit `0beeaf5`..`cec28ff`), chuỗi `"panic: init exiting"` khi kiểm thử expected-panic có thể bị trễ qua pipe hoặc xen lẫn prompt `"$ "` của shell.
- **Cách sửa:** `test_runner.py` không dùng `sleep` cố định mà dùng `select()` chờ đúng chuỗi `"init: starting sh"`, lưu `post_cmd_idx`, loại bỏ `"$ "` khỏi luồng decode và bắt cả `"panic:"` lẫn `"init exiting"` trong timeout `20s` rồi dọn sạch bằng `os.killpg(..., SIGKILL)`. Với `./test-xv6.py crash`, đã kiểm chứng chạy thật trên bản `LOCKSTAT=1` đạt `3/3 OK` (`results/week8/crash.log`).

---

## Nhóm 4: Cách kiểm chứng (Verification Strategy)

### Q4.1. Từng cơ chế trong thiết kế được kiểm chứng bằng oracle nào?
Mỗi yêu cầu cốt lõi gắn với một kiểm thử tự động có oracle định lượng trong `user/locktest.c`:

| Cơ chế / Yêu cầu | Bài kiểm thử | Oracle khẳng định đúng |
|---|---|---|
| Kiểm tra biên syscall & toggle | `BOUNDARY` | `ctl(999)`/`ctl(-1)`/`buf=0`/`max=-1` trả `-1`; `max=0` trả `0`; `ENABLE`/`DISABLE`/`STATUS` chuyển đúng `1->0->1` |
| Đếm chính xác lượt `acquire()` | `LS01` | 30 `write` + 30 `read` trên 1 pipe cô lập cho đúng delta `acquisitions == 60` |
| Không báo contention giả | `LS02` | 100 cặp `write`/`read` tuần tự 1 CPU cho `acquisitions == 200`, `contended == 0`, `failed == 0` |
| Phát hiện contention đa nhân | `LS03` | 4 worker × 200 ops trên `CPUS=4` bắt buộc `contended > 0` và `failed > 0`; `CPUS=1` kiểm tra `total_acq > 0` |
| Bất biến toán học & metadata | `LS04` | Mọi record trong snapshot thỏa `id != 0`, không trùng `id`, tên NUL-terminated, `contended <= acq`, `failed >= contended` |
| Phân biệt nhiều lock trùng tên | `LS05` | Hai pipe độc lập (`15` và `45` writes) + nhiều `"proc"` luôn có `id` khác nhau, không cộng dồn nhầm |
| Seqlock `stat_seq` lock-free | `LS06` | 3 writer đa nhân chạy liên tục song song với 150 snapshot `lockstat()` liên tiếp: `0` corruptions |
| Baseline reset & concurrent reset | `LS07` | Delta cộng dồn (`10 -> 35`), reset về `0` logic (`post-reset == 12`) và 30 lượt reset xen kẽ 2 writer không tạo giá trị âm/lệch |
| Tràn bảng 192 & slot reuse | `LS08` | Lấp đầy `192/192`, `dropped` tăng, pipe thứ 193+ vẫn I/O đúng; đóng hết pipe trả về `count` ban đầu (`leak=0`) và cấp lại được slot |
| CLI định dạng máy đọc & sort | `CLI: --raw`, `--raw --sort=acquires` | Định dạng TAB-delimited `ID\tNAME\tACQUIRES\tCONTENDED\tFAILED_SPINS` không vỡ cột `"sleep lock"`, thỏa invariant và thứ tự sắp xếp giảm dần |
| Expected panic không treo runner | `Expected-Panic` | `echo SIMULATE_PANIC; kill 1` bắt đúng `panic: init exiting` và dọn sạch tiến trình QEMU |

*(Phân loại độ phủ trong suite `18/18`: gồm **11** case có oracle nội dung/kịch bản chặt [`BOUNDARY`, `LS01`–`LS08`, `Contention`, `Expected-Panic`], **2** case CLI `--raw` có kiểm tra parser & sort invariant, và **5** smoke check CLI kiểm tra exit code/marker hiển thị; ngoài ra có hook `IN01` đang `SKIP` khi chưa ghép `kprof`.)*

### Q4.2. Vì sao chạy Long-Stress 30 chu kỳ trên cả `CPUS=1` và `CPUS=4`, thay vì chỉ chạy 1 lần test đơn lẻ?
- **Trả lời nhanh:** Lỗi rò rỉ slot `unregister_lock()`, race trong seqlock, hoặc kẹt lock dưới tải hỗn hợp chỉ lộ rõ khi lặp nhiều chu kỳ đóng/mở đối tượng động xen kẽ `reset` và đa CPU.
- **Bằng chứng thực tế (`results/week8/long_stress_cpus4.log`, `long_stress_cpus1.log`):**
  - Chạy `10` lần khởi động QEMU độc lập × `3` chu kỳ liên tục = `30` chu kỳ cho mỗi cấu hình `CPUS=4` và `CPUS=1` (cùng `10×1` lượt stress ở Tuần 6 và `30` chu kỳ ở Tuần 7).
  - Mỗi chu kỳ chạy đồng thời 4 worker (`fork/exit` + tranh chấp `pipe` + `sbrk` + đóng/mở `pipe` động + file I/O) trong lúc cha đọc snapshot và reset xen kẽ.
  - Kết quả Tuần 8: **10/10 boots, 30/30 cycles PASS** ở cả hai cấu hình; sau mọi chu kỳ đều trở về `reg_active=156/192`, **`leak=0`**, **`dropped=0`**, không có lỗi invariant.

### Q4.3. Hệ thống CI Cross-platform và Kiểm thử hồi quy xv6 gốc bảo đảm tính tái lập thế nào?
- **CI chuyên trách `lockstat` (`.github/workflows/lockstat_ci.yml`):** Tự động cài toolchain trên `ubuntu-latest`, kiểm tra format (`make fmt`), clean build cả **hai** cấu hình `LOCKSTAT=0` và `LOCKSTAT=1`, chạy full suite `CPUS=4` & `CPUS=1` (`18/18 PASS`), long-stress smoke `3×2` chu kỳ, overhead smoke benchmark 3 runs và demo 5 bước (gồm `usertests`), cuối cùng xuất artifact `lockstat-week8-ci-results`.
- **CI đa nền tảng (`.github/workflows/test.yml`):** Kiểm tra build trên cả `ubuntu` (`gcc-riscv64-linux-gnu`) và `macos-latest` (`riscv64-elf-gcc`), đồng thời chạy `./test-xv6.py usertests` và `./test-xv6.py crash`.
- **Hồi quy xv6 gốc và tích hợp:** `./test-xv6.py -q usertests` (`results/week8/usertests.log`) và full `./test-xv6.py usertests` (`results/week8/usertests_full.log`) đạt `ALL TESTS PASSED`; `./test-xv6.py crash` (`results/week8/crash.log`) đạt `3/3 OK`; chạy trực tiếp `usertests -q` kết hợp `lockstat` trên `CPUS=4` (`results/week8/usertests_lockstat.log`) xác nhận contention thực tế trên `virtio_disk`, `wait_lock`, `proc`, `log`, `kmem`.
- *(Minh bạch phạm vi còn lại:)* Hook `IN01` (`detect_kprof()` kèm hậu kiểm `; echo IN01_DONE` sau `CONTENTION_TEST: [PASS]`) sẵn sàng kích hoạt ngay khi `kprof` hợp nhất vào `main`; phần `grind` dài (`IN04`) nằm ở đợt kiểm thử tích hợp chung trên `main`.
