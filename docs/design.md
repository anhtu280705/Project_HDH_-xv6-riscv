# Thiết kế kỹ thuật Module Lock Statistics (`lockstat`)

Tài liệu này mô tả kiến trúc bên trong, cấu trúc dữ liệu, cơ chế đồng bộ hóa và các invariant bắt buộc của module `lockstat` trên nhánh `feature/lockstat` (`xv6-riscv-rev5`).

---

## 1. Phạm vi và định nghĩa Metric

### 1.1. Phạm vi đo đạc
- **Bao phủ toàn bộ `struct spinlock`** trong kernel xv6 (bao gồm các spinlock tĩnh như `kmem.lock`, `tickslock`, `pid_lock`, `wait_lock`, `proc[i].lock`, `bcache.lock`, `itable.lock`, `ftable.lock`, `log.lock`, `cons.lock`, `pr.lock`, `disk.vdisk_lock`, spinlock bảo vệ bên trong `struct sleeplock` (`lk->lk`), và spinlock động trong `struct pipe`).
- **Giới hạn đối với `struct sleeplock`:** `lockstat` chỉ đo tầng spinlock nội bộ (`lk->lk`) bảo vệ trạng thái ngủ/thức của `sleeplock`. Thời gian một tiến trình ở trạng thái `sleep()` chờ lấy `sleeplock` **không** được tính vào `failed_attempts` hay `contended_acquisitions`.

### 1.2. Định nghĩa 3 metric cốt lõi
Với mỗi instance spinlock trong kỳ đo hiện tại:
1. `acquisitions`: Số lần CPU chiếm được lock thành công (mỗi lần `acquire()` thành công tăng đúng `1`).
2. `contended_acquisitions`: Số lần `acquire()` gặp ít nhất một lần thử atomic test-and-set thất bại trước khi chiếm được lock (`spins > 0`). Luôn thỏa mãn `0 <= contended_acquisitions <= acquisitions`.
3. `failed_attempts` (`FAILED_SPINS` trên CLI): Tổng số vòng spin thất bại của `__sync_lock_test_and_set(&lk->locked, 1) != 0` trước khi chiếm được lock. Luôn thỏa mãn `failed_attempts >= contended_acquisitions`.

> **Lưu ý diễn giải:** `failed_attempts` đo số lần lặp test-and-set thất bại, **không** phải thời gian chờ tính bằng nanoseconds hay số chu kỳ CPU tuyệt đối.

---

## 2. Cấu trúc dữ liệu và Kiến trúc tổng thể

### 2.1. Trường mở rộng trong `struct spinlock` (`kernel/spinlock.h`)

```c
struct spinlock {
  uint locked;
  char *name;
  struct cpu *cpu;

  uint stat_seq;
  uint acquisitions;
  uint contended_acquisitions;
  uint failed_attempts;

  uint base_acq;
  uint base_cont;
  uint base_fail;
};
```

- Các bộ đếm gắn trực tiếp vào từng `struct spinlock` để người giữ lock cập nhật tại chỗ (in-place) ngay sau khi chiếm được lock mà không phải tìm kiếm trong bảng toàn cục ở đường nóng `acquire()`.
- Bộ ba `base_acq`, `base_cont`, `base_fail` lưu mốc baseline cho phép reset logic không xóa trực tiếp raw counters khi các CPU khác có thể đang truy cập.
- Tất cả 7 trường mở rộng này được giữ cố định trong `kernel/spinlock.h` ở cả hai cấu hình `LOCKSTAT=1` và `LOCKSTAT=0` để giữ nguyên bố cục cấu trúc dữ liệu giữa hai chế độ biên dịch (đánh đổi: `LOCKSTAT=0` khác binary stock xv6 `4ded343` về kích thước `struct spinlock`).

### 2.2. Bảng đăng ký `lock_registry` (`kernel/spinlock.c`)

- Dung lượng cố định: `#define MAX_REG_LOCKS 192`.
  - Khi boot chuẩn xv6, có **155** lock tĩnh khởi tạo sẵn (`cons`, `pr`, `kmem`, `nextpid`, `wait_lock`, `64` `proc`, `time`, `bcache`, `30` `sleep lock` của buffer cache, `itable`, `50` `sleep lock` của inode, `ftable`, `log`, `virtio_disk`), cộng thêm pipe ban đầu cho shell/test (thường `156` slot hoạt động ở trạng thái rảnh).
  - Phần dư (~36 slot) dành cho pipe động, đồng thời kích thước 192 đủ gọn để kiểm thử tràn bảng (`LS08`) mà không cần mở hàng nghìn file descriptor.
- Mỗi slot `struct lock_slot` lưu `{ struct spinlock *lk; uint id; }`.
- Biến `next_lock_id` bắt đầu từ `1` và bỏ qua `0` nếu tràn 32-bit, bảo đảm mọi lock hoạt động luôn có `id != 0` phân biệt được hai lock trùng tên (ví dụ nhiều `"pipe"` hoặc 64 `"proc"`).
- Nếu `lock_registry` đầy khi `initlock()` được gọi: hệ thống **không crash** và không ghi vượt mảng; `reg_overflow_count` tăng lên để `lockstat info` / `LOCKSTAT_CTL_DROPPED` quan sát được, còn bản thân spinlock vẫn hoạt động bình thường.

---

## 3. Các Invariant đồng bộ hóa và An toàn bộ nhớ

### 3.1. Chống đệ quy Instrumentation (`reg_lock`)
- Mọi thao tác trên `lock_registry` (`initlock`, `unregister_lock`, `lockstat_read_chunk`, `lockstat_reset`, `lockstat_count`, `lockstat_dropped`) được bảo vệ bởi khóa thô nội bộ `reg_lock`.
- `reg_acquire()` / `reg_release()` chỉ dùng `push_off()` / `__sync_lock_test_and_set(&reg_lock, 1)` / `__atomic_store_n(&reg_lock, 0, __ATOMIC_RELEASE)` / `pop_off()`, **không** gọi lại `acquire()` / `release()`. Do đó không bao giờ xảy ra đệ quy hoặc deadlock do tự instrument.

### 3.2. Cập nhật Counter trong `acquire()` không ghi chung lúc spin
1. Khi chờ lock (`while (__sync_lock_test_and_set(&lk->locked, 1) != 0)`), CPU chỉ đếm cục bộ trên biến stack `spins` và `contended`, tuyệt đối không ghi vào trường bộ nhớ dùng chung của `lk` để tránh cache-line bouncing và data race giữa nhiều CPU cùng chờ.
2. Chỉ khi `__sync_lock_test_and_set` trả về `0` (CPU hiện tại đã là **chủ sở hữu duy nhất** của `lk`, ngắt đã tắt qua `push_off()`), CPU mới cập nhật counters. Vì lock chưa được `release()`, không có writer thứ hai nào sửa được `lk->acquisitions`, `lk->contended_acquisitions`, `lk->failed_attempts` hay `lk->stat_seq`.

### 3.3. Lock-free Seqlock (`stat_seq`) cho Snapshot Reader
- **Writer (`acquire()`):**
  1. Đọc `seq = __atomic_load_n(&lk->stat_seq, __ATOMIC_RELAXED)`.
  2. Công bố số lẻ `seq + 1` với `__ATOMIC_SEQ_CST` (ngăn việc cập nhật counter trồi lên trước lúc đánh dấu "đang ghi").
  3. Cập nhật `acquisitions`, và nếu `contended != 0` thì cập nhật `contended_acquisitions` và `failed_attempts`.
  4. Công bố số chẵn `seq + 2` với `__ATOMIC_RELEASE` (bảo đảm mọi ghi counter đã hiển thị trước khi `stat_seq` chuyển sang chẵn).
- **Reader (`read_raw_counters()`):**
  1. Đọc `s1 = __atomic_load_n(&lk->stat_seq, __ATOMIC_ACQUIRE)`. Nếu `s1 & 1` (writer đang ở giữa 3 lệnh store), lặp lại.
  2. Đọc `acq`, `cont`, `fail` với `__ATOMIC_RELAXED`.
  3. Chèn `__atomic_thread_fence(__ATOMIC_ACQUIRE)` rồi đọc `s2 = __atomic_load_n(&lk->stat_seq, __ATOMIC_RELAXED)`.
  4. Nếu `s1 != s2 || (s1 & 1)`, lặp lại để loại bỏ torn read.
- **Tính chất không deadlock giữa `reg_lock` và `stat_seq`:** Khi reader đang giữ `reg_lock` và gặp `s1 & 1`, writer trên CPU khác đã hoàn tất chiếm `lk` và đã tắt interrupt (`push_off()`), chỉ còn vài lệnh ghi thanh ghi trước khi đặt `stat_seq = seq + 2` và không hề yêu cầu `reg_lock`. Vì vậy reader không bao giờ bị treo chờ `reg_lock`.

### 3.4. Chống Use-After-Free (Lifetime Policy)
- Các lock tĩnh sống suốt vòng đời kernel.
- Đối với lock động duy nhất (`struct pipe` trong `kernel/pipe.c`), cả đường hủy bình thường `pipeclose()` (khi `readopen == 0 && writeopen == 0`, ngay sau `release(&pi->lock)`) và đường lỗi `pipealloc()` đều gọi `unregister_lock(&pi->lock)` **trước** `kfree((char *)pi)`.
- Vì `unregister_lock()` chiếm `reg_lock` để xóa con trỏ `lk` khỏi `lock_registry`, mà `lockstat_read_chunk()` và `lockstat_reset()` chỉ dereference `lk` khi đang giữ `reg_lock`, không bao giờ tồn tại con trỏ treo dẫn tới Use-After-Free.

### 3.5. Baseline-Delta Reset & Copyout an toàn
- `lockstat_reset()` giữ `reg_lock`, đọc snapshot raw từng lock qua `read_raw_counters()` và gán vào `base_acq`, `base_cont`, `base_fail` (không ghi đè raw counters của `acquire()`).
- `lockstat_read_chunk()` giữ `reg_lock`, tính `da = acq - base_acq` (số học unsigned modulo $2^{32}$), chỉ xuất lock có `da > 0` vào buffer cục bộ tối đa `LOCKSTAT_CHUNK = 8` phần tử (`256 bytes` trên kernel stack), rồi **thả `reg_lock` trước khi gọi `copyout()`** trong `sys_lockstat()`. Điều này bảo đảm không giữ spinlock qua thao tác ghi bộ nhớ người dùng và tránh tràn kernel stack 4 KiB.

### 3.6. Điều khiển Compile-time và Runtime
- **Compile-time (`LOCKSTAT=0` → `-DLOCKSTAT_NO_INST`):** Loại bỏ toàn bộ mã instrumentation và đăng ký bảng trong `kernel/spinlock.c` (`acquire()`, `initlock()`, `unregister_lock()`, `printalllockstat()`), trong khi `struct spinlock` ở `kernel/spinlock.h` vẫn giữ 7 trường thống kê (+28 bytes/struct) để bảo toàn kích thước cấu trúc dữ liệu. `lockstat_cap()`, `lockstat_count()`, `lockstat_dropped()`, `lockstat_is_enabled()` trả về `0`; `lockstat_set_enabled(1)` trả về `-1`.
- **Runtime (`LOCKSTAT_CTL_ENABLE` / `DISABLE`):** Cập nhật nguyên tử biến `lockstat_enabled` (`__ATOMIC_SEQ_CST` khi ghi, `__ATOMIC_RELAXED` ở đường nhanh `acquire()` và `__ATOMIC_ACQUIRE` ở `LOCKSTAT_CTL_STATUS`). Khi tắt tại runtime, `lock_registry` vẫn duy trì đăng ký để giữ lifecycle chính xác, còn `acquire()` bỏ qua phần đếm và cập nhật `stat_seq`.

---

## 4. Các giới hạn đã biết

1. **Snapshot gần nhất quán (Per-lock Atomic, Global Approximate):** Mỗi bản ghi lock trong snapshot nhất quán tuyệt đối (không bị torn read giữa `acquisitions`, `contended_acquisitions` và `failed_attempts`), nhưng giữa các bản ghi khác nhau trong cùng một lần gọi `sys_lockstat()` có thể lệch thời điểm nhẹ vì `sys_lockstat()` đọc từng chunk 8 lock theo chỉ số `cursor` tăng dần và nhả `reg_lock` trước mỗi lần `copyout()`. Ngoài ra, nếu một lock động (`pipe`) ở vị trí `< cursor` bị `unregister_lock()` và một lock mới tái sử dụng đúng slot đó giữa hai chunk, lock mới sẽ chưa xuất hiện ở lượt snapshot đang đọc dở mà sẽ thấy ở lần gọi tiếp theo.
2. **Đếm số lần thử thất bại và giới hạn tràn 32-bit (`uint`):** `failed_attempts` phụ thuộc tốc độ vòng lặp spin của CPU/QEMU TCG và không quy đổi tuyến tính ra thời gian thực. Do cả `user/printf.c` và `kernel/printk.c` đều hỗ trợ `%u`, `lockstat` CLI và `printlockstat()` in toàn bộ counter ở dạng unsigned (không gặp lỗi âm số tại ngưỡng $2^{31}$); tuy nhiên sau thời gian chạy tranh chấp cực dài vượt $2^{32}$ lượt spin (`failed_attempts`) hoặc `acquire`, biến `uint` 32-bit có thể quay vòng modulo $2^{32}$.
3. **Tràn registry khi > 192 lock hoạt động đồng thời:** Các lock vượt ngưỡng 192 vẫn khóa/mở bình thường nhưng không được theo dõi cho đến khi có slot được giải phóng (`unregister_lock`), số lần lỡ được ghi nhận qua `dropped`.
4. **Hành vi `CPUS=1`:** Trên đơn nhân QEMU, interrupt bị tắt suốt thời gian giữ spinlock nên không có hai CPU cùng tranh chấp spinlock (`contended` và `failed` bằng `0` trên workload đơn nhân; đây là hành vi đúng của spinlock xv6).
