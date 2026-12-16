# Phần Báo cáo Kỹ thuật & Đóng góp Cá nhân: Module `lockstat`

- **Đề tài:** Đề tài 3 — *Kernel Debugging and Observability Toolkit* (`xv6-riscv`)
- **Thành viên phụ trách:** Nguyễn Tuấn Việt (`viet241129`, MSSV: `20233713`)
- **Phạm vi module:** Thống kê khóa xoay (*Lock Statistics* — `lockstat`), Bộ chạy kiểm thử tự động (*Test Runner*), Stress/Leak Automation và CI QEMU
- **Nhánh & Mốc đóng băng:** Nhánh `feature/lockstat` (PR `#1`, dựa trên `xv6-riscv-rev5` / merge-base `4ded343`; backup tag Tuần 7: `backup-week7-clean` tại commit `6c63314`, kèm các bản chỉnh sửa cleanup/tài liệu Tuần 8 trên working tree)

> **Lưu ý minh bạch về trạng thái tích hợp:** Tại thời điểm chuẩn bị tài liệu Tuần 9, phần mã nguồn module `lockstat`, `test_runner.py` / `test_runner.sh` và pipeline CI trên nhánh `feature/lockstat` đã hoàn tất kiểm thử và đóng băng kỹ thuật theo kế hoạch Tuần 8. Nhánh `origin/main` hiện mới có tài liệu khung của nhóm (`AGENTS.md`, `Ke-hoach-va-phan-cong-de-tai-3-xv6.md`), chưa hợp nhất hai module `backtrace` (Sơn) và `kprof` (Tú), do đó bài kiểm thử tích hợp `IN01` (`kprof` + `lockstat`) đang ở trạng thái `SKIP` tự động qua hàm `detect_kprof()` trong `test_runner.py` và kiểm thử `grind` dài (`IN04`) chưa chạy trong phạm vi nhánh `feature/lockstat`.

---

## 1. Mục tiêu và Phạm vi của Module `lockstat`

Trên hệ điều hành đa nhân `xv6-riscv`, nhiều tác vụ hệ thống (cấp phát trang nhớ `kmem`, quản lý tiến trình `proc`, bảng file `ftable`, bộ đệm khối `bcache`, đường ống `pipe`, đồng hồ `time`) đồng bộ bằng `struct spinlock`. Khi mở rộng lên nhiều CPU (`CPUS=4`), việc xác định khóa nào bị gọi nhiều nhất và khóa nào chịu tranh chấp cao nhất là bài toán cốt lõi mà timer sampling profiler khó quan sát trọn vẹn do spinlock tắt ngắt (`push_off()`).

Module `lockstat` được xây dựng nhằm:
1. Theo dõi chính xác hoạt động của từng *instance* `struct spinlock` trong kernel theo thời gian chạy với 3 chỉ số chuẩn hóa:
   - `acquisitions`: tổng số lần chiếm khóa `acquire()` thành công trong kỳ đo.
   - `contended_acquisitions`: số lần `acquire()` gặp ít nhất một lần thử atomic test-and-set thất bại trước khi chiếm được khóa (`spins > 0`).
   - `failed_attempts` (hiển thị là `FAILED_SPINS` trên CLI): tổng số vòng thử `__sync_lock_test_and_set(&lk->locked, 1) != 0` thất bại trước khi chiếm được khóa.
2. Cung cấp giao diện system call (`SYS_lockstat`, `SYS_lockstat_ctl`) và công cụ user-space `lockstat` hỗ trợ chụp snapshot, sắp xếp theo mức tranh chấp hoặc lượt lấy khóa, đặt mốc reset không gây race, đo biến thiên động theo cửa sổ thời gian (`delta`), bật/tắt runtime, đồng thời hỗ trợ phím tắt console `Ctrl-L` (`printalllockstat()`).
3. Bảo đảm an toàn đồng thời trên `CPUS=1` và `CPUS=4`, không tạo deadlock/đệ quy tự instrument, không gây *Use-After-Free* khi pipe động bị giải phóng, kiểm soát tràn bảng đăng ký và duy trì đầy đủ khả năng hoạt động của `usertests` và `crash`.

### Giới hạn phạm vi đã chốt
- **Bao phủ toàn bộ `struct spinlock`**, bao gồm cả spinlock nội bộ `lk->lk` (tên `"sleep lock"`) nằm trong `struct sleeplock` của `bcache` và `itable`, cũng như các spinlock cấp phát động trong `struct pipe`.
- **Không đo thời gian ngủ của `struct sleeplock`:** `lockstat` đo lượt `acquire(&lk->lk)` trên spinlock bảo vệ trạng thái ngủ/thức, **không** tính thời gian tiến trình đi `sleep()` chờ `sleeplock` vào `contended_acquisitions` hay `failed_attempts`.
- **`failed_attempts` không phải thời gian chờ:** Chỉ số này phản ánh số vòng lặp spin test-and-set thất bại, phụ thuộc tốc độ vòng lặp và cơ chế dịch khối của QEMU TCG, không quy đổi trực tiếp sang nanoseconds hay chu kỳ đồng hồ thực.

---

## 2. Thiết kế và Kiến trúc Hệ thống

### 2.1. Cấu trúc dữ liệu Kernel (`kernel/spinlock.h`, `kernel/spinlock.c`)

#### Bộ đếm tại chỗ trên `struct spinlock`
Mỗi `struct spinlock` được mở rộng thêm 7 trường kiểu `uint`:
- Nhóm dữ liệu thô do chủ sở hữu khóa cập nhật: `stat_seq`, `acquisitions`, `contended_acquisitions`, `failed_attempts`.
- Nhóm mốc baseline cho thao tác reset logic: `base_acq`, `base_cont`, `base_fail`.

Việc đặt bộ đếm trực tiếp trên `struct spinlock` giúp CPU vừa chiếm được khóa có thể cập nhật tại chỗ (*in-place*) mà không phải tìm kiếm trong bảng toàn cục trên đường nóng `acquire()`.

#### Bảng đăng ký `lock_registry` (192 slot) và định danh `id` duy nhất
Trong `kernel/spinlock.c`, kernel duy trì bảng tĩnh:
- `#define MAX_REG_LOCKS 192`
- `struct lock_slot { struct spinlock *lk; uint id; };`
- Các biến trạng thái được bảo vệ bởi `reg_lock`: `lock_registry[MAX_REG_LOCKS]`, `next_lock_id` (khởi đầu bằng `1`), `reg_active_count`, `reg_overflow_count`.

**Lý do chọn dung lượng `192` và cấp `id` duy nhất:**
- Khi `xv6-riscv` khởi động chuẩn (`kernel/param.h`: `NPROC=64`, `NBUF=30`, `NINODE=50`), kernel khởi tạo sẵn **155** spinlock tĩnh: `cons` (1), `pr` (1), `kmem` (1), `nextpid` (1), `wait_lock` (1), `proc` (64), `time` (1), `bcache` (1), `sleep lock` của `bcache.buf` (30), `itable` (1), `sleep lock` của `itable.inode` (50), `ftable` (1), `log` (1), `virtio_disk` (1). Khi shell khởi động thêm pipe điều khiển, hệ thống ở trạng thái rảnh thường dùng `156/192` slot.
- Khoảng dư ~36 slot đủ cho các pipe động thông thường trong workload thực tế và stress test, đồng thời đủ nhỏ gọn để test tràn bảng `LS08` kiểm chứng được trong giới hạn `NOFILE=16` và `NPROC=64` của xv6.
- Nhiều thực thể khóa dùng chung tên hiển thị (64 khóa `"proc"`, 80 khóa `"sleep lock"`, nhiều khóa `"pipe"`). Hàm `alloc_lock_id()` cấp số `id` tăng dần khác `0` (nếu tràn 32-bit quay về `0` sẽ bỏ qua `0` để sang `1`), giúp công cụ user-space và `lockstat delta` phân biệt chính xác từng khóa độc lập.
- Nếu bảng đầy khi `initlock()` được gọi: hàm không ghi đè slot cũ, không ghi vượt biên mảng mà tăng `reg_overflow_count` (quan sát được qua `LOCKSTAT_CTL_DROPPED` / `lockstat info`); bản thân spinlock thứ 193 trở đi vẫn hoạt động khóa/mở bình thường.

### 2.2. Các cơ chế đồng bộ hóa và Invariant bắt buộc

#### 1. Khóa bảo vệ nội bộ `reg_lock` không đệ quy
Toàn bộ thao tác trên `lock_registry` (`initlock`, `unregister_lock`, `lockstat_read_chunk`, `lockstat_reset`, `lockstat_count`, `lockstat_dropped`) dùng cặp hàm `reg_acquire()` / `reg_release()` trên biến tĩnh `static uint reg_lock = 0`:
- `reg_acquire()`: gọi `push_off()`, vòng chờ `__sync_lock_test_and_set(&reg_lock, 1) != 0`, sau đó `__sync_synchronize()`.
- `reg_release()`: gọi `__atomic_store_n(&reg_lock, 0, __ATOMIC_RELEASE)` rồi `pop_off()`.

Cơ chế này tách biệt hoàn toàn khỏi `acquire()`/`release()`, triệt tiêu tuyệt đối nguy cơ instrumentation tự gọi lại chính nó gây đệ quy hoặc deadlock.

#### 2. Cập nhật bộ đếm không ghi chung trong lúc spin
Trong `acquire(struct spinlock *lk)`:
1. Ngắt trên CPU hiện tại bị tắt ngay bằng `push_off()`.
2. Trong vòng lặp `while (__sync_lock_test_and_set(&lk->locked, 1) != 0)`, CPU **chỉ tăng biến cục bộ trên stack** (`spins++`, `contended = 1`), tuyệt đối không ghi vào vùng nhớ dùng chung của `lk` để tránh *cache-line bouncing* giữa các hart đang tranh chấp.
3. Chỉ sau khi chiếm được khóa và thực hiện `__sync_synchronize()`, CPU hiện tại trở thành chủ sở hữu duy nhất của `lk` trước khi `release()`, nên không tồn tại writer thứ hai ghi đồng thời vào bộ đếm của khóa đó.

#### 3. Lock-free Seqlock (`stat_seq`) cho Snapshot Reader
Để hàm đọc `read_raw_counters()` lấy được bộ ba `(acquisitions, contended_acquisitions, failed_attempts)` nhất quán tại cùng một thời điểm mà không cần lấy chính khóa `lk`:
- **Phía writer (`acquire()`):**
  1. Đọc `seq = __atomic_load_n(&lk->stat_seq, __ATOMIC_RELAXED)`.
  2. Công bố số lẻ `seq + 1` với `__ATOMIC_SEQ_CST` để chặn các phép ghi counter trồi lên trước lúc đánh dấu đang cập nhật.
  3. Cập nhật `acquisitions`, và nếu `contended != 0` thì cập nhật `contended_acquisitions` và `failed_attempts` (`__ATOMIC_RELAXED`).
  4. Công bố số chẵn `seq + 2` với `__ATOMIC_RELEASE` để bảo đảm mọi phép ghi counter đã hiển thị ra bộ nhớ trước khi `stat_seq` chuyển sang chẵn.
- **Phía reader (`read_raw_counters()`):**
  1. Đọc `s1 = __atomic_load_n(&lk->stat_seq, __ATOMIC_ACQUIRE)`. Nếu `s1 & 1` (writer đang ghi dở), quay vòng thử lại.
  2. Đọc `acq`, `cont`, `fail` với `__ATOMIC_RELAXED`.
  3. Chèn `__atomic_thread_fence(__ATOMIC_ACQUIRE)`, rồi đọc `s2 = __atomic_load_n(&lk->stat_seq, __ATOMIC_RELAXED)`.
  4. Nếu `s1 != s2 || (s1 & 1)` (bị writer xen giữa), đọc lại từ đầu.

**Tính chất không deadlock:** Khi reader giữ `reg_lock` và gặp `s1 & 1`, writer trên CPU khác đã chiếm xong `lk`, đã tắt ngắt, chỉ cần vài lệnh ghi thanh ghi để đóng `stat_seq` về chẵn và **không bao giờ** cần lấy `reg_lock`. Ngược lại, mọi hàm giữ `reg_lock` không bao giờ gọi `acquire(lk)`. Đồ thị chờ khóa hoàn toàn không có chu trình (*acyclic*).

#### 4. Bảo vệ vòng đời khóa động (Chống Use-After-Free)
Nguồn spinlock động duy nhất trong kernel xv6 là `struct pipe` (`kernel/pipe.c`). Cả hai đường giải phóng — nhánh lỗi `bad:` trong `pipealloc()` và nhánh hủy khi `pi->readopen == 0 && pi->writeopen == 0` trong `pipeclose()` (ngay sau `release(&pi->lock)`) — đều gọi `unregister_lock(&pi->lock)` **trước** `kfree((char *)pi)`. Vì `unregister_lock()` giữ `reg_lock` để xóa `lk` khỏi `lock_registry`, mà `lockstat_read_chunk()` và `lockstat_reset()` chỉ truy cập `lk` trong khi giữ `reg_lock`, không thể xảy ra tình huống reader dereference con trỏ đã bị giải phóng.

#### 5. Baseline-Delta Reset & Chunked Copyout an toàn
- `lockstat_reset()` giữ `reg_lock`, đọc giá trị nhất quán qua `read_raw_counters()` và gán vào `base_acq`, `base_cont`, `base_fail` thay vì ghi `0` vào raw counters đang được `acquire()` sử dụng. Khi xuất dữ liệu, `lockstat_read_chunk()` tính hiệu unsigned `da = acq - lk->base_acq` (an toàn modulo `2^32`) và chỉ xuất những khóa có `da > 0`.
- `sys_lockstat()` trong `kernel/sysproc.c` không cấp phát mảng 192 phần tử (`192 × 32 = 6144 bytes > 4096 bytes` kernel stack) và không giữ `reg_lock` khi gọi `copyout()`. Thay vào đó, hàm đọc từng lô `LOCKSTAT_CHUNK = 8` phần tử (`256 bytes` trên stack), **nhả `reg_lock`** rồi mới `copyout()` ra vùng nhớ user.

### 2.3. Điều khiển Compile-time (`LOCKSTAT=0/1`), Runtime (`LOCKSTAT_CTL_*`), Syscall và CLI

#### Điều khiển 2 tầng
1. **Compile-time (`Makefile`):** Mặc định `LOCKSTAT ?= 1`. Khi biên dịch với `make LOCKSTAT=0 fs.img`, cờ `-DLOCKSTAT_NO_INST` được truyền vào `CFLAGS`, loại bỏ toàn bộ logic registry và bộ đếm trong `kernel/spinlock.c` (`acquire()`, `initlock()`, `unregister_lock()`, `printalllockstat()`), trong khi `struct spinlock` ở `kernel/spinlock.h` vẫn giữ 7 trường thống kê (+28 bytes/struct) để giữ nguyên kích thước cấu trúc dữ liệu (lưu ý: do giữ 7 trường này nên `LOCKSTAT=0` khác binary stock xv6 `4ded343`). Khi đó `lockstat_cap()`, `lockstat_count()`, `lockstat_dropped()`, `lockstat_is_enabled()` trả về `0`, còn `LOCKSTAT_CTL_ENABLE` trả về `-1`.
2. **Runtime (`LOCKSTAT_CTL_ENABLE` / `DISABLE` / `STATUS`):** Cập nhật nguyên tử biến `lockstat_enabled` (`__ATOMIC_SEQ_CST` khi ghi, `__ATOMIC_ACQUIRE` khi đọc trạng thái, `__ATOMIC_RELAXED` ở đường nhanh `acquire()`). Khi tắt ở runtime, `lock_registry` vẫn duy trì đăng ký/hủy đăng ký để không làm hỏng theo dõi vòng đời khi bật lại, trong khi `acquire()` bỏ qua phần đếm và cập nhật `stat_seq`. Đặc biệt, biến cục bộ `track` được nạp một lần duy nhất ở đầu `acquire()` để quyết định trọn vẹn cho cả vòng spin lẫn cặp đóng mở `stat_seq`.

#### Giao diện System Call (`kernel/types.h`, `kernel/syscall.h`, `kernel/sysproc.c`, `user/user.h`)
- Cấu trúc truyền qua ABI (`sizeof(struct lockstat) == 32 bytes`):
  ```c
  struct lockstat {
    uint id;
    char name[16];
    uint acquisitions;
    uint contended_acquisitions;
    uint failed_attempts;
  };
  ```
- Hai syscall:
  - `SYS_lockstat` (`27`): `int lockstat(struct lockstat *buf, int max);` — kiểm tra chặt `max < 0` (`-1`), `max == 0` (`0`), `buf == 0` (`-1`), tràn địa chỉ `dst + bytes < dst` hoặc `copyout()` lỗi (`-1`).
  - `SYS_lockstat_ctl` (`25`): `int lockstat_ctl(int cmd);` với các mã `LOCKSTAT_CTL_RESET (1)`, `CAP (2)`, `COUNT (3)`, `DROPPED (4)`, `ENABLE (5)`, `DISABLE (6)`, `STATUS (7)`; lệnh ngoài danh sách trả `-1`.

#### Giao diện người dùng `lockstat` (`user/lockstat.c`) & Console Shortcut (`kernel/console.c`)
- `lockstat` / `lockstat --sort=contended`: in bảng `ID`, `LOCK NAME`, `ACQUIRES`, `CONTENDED`, `FAILED_SPINS` (kiểu `%u`), sắp giảm dần theo `CONTENDED` (tie-break theo `FAILED_SPINS`).
- `lockstat --sort=acquires`: sắp giảm dần theo `ACQUIRES`.
- `lockstat --raw`: xuất định dạng máy đọc ổn định phân tách bằng TAB (`ID\tNAME\tACQUIRES\tCONTENDED\tFAILED_SPINS`), không kẻ khung, hỗ trợ kết hợp `--raw --sort=acquires` / `--sort=contended`.
- `lockstat info`: hiển thị `active`, `capacity` (`192`), `dropped` và `enabled`.
- `lockstat reset`: đặt lại mốc baseline logic về `0`.
- `lockstat delta [sec] [--raw]`: chụp 2 snapshot cách nhau `sec * 10` ticks (mặc định `10` ticks ≈ 1 giây) và tính biến thiên theo `id` mà không tác động đến baseline hệ thống.
- `lockstat enable|on`, `lockstat disable|off`, `-h|--help`: điều khiển runtime hoặc in hướng dẫn; cờ lạ thoát với mã lỗi `1`.
- Tổ hợp phím `Ctrl-L` trong `consoleintr()` (`kernel/console.c`) gọi `printalllockstat()` để quan sát nhanh các lock chính ngay trong interrupt context của console.
- **Lưu ý 32-bit & Chunked Cursor:** Vì cả `user/printf.c` và `kernel/printk.c` đều hỗ trợ `%u`, mọi bộ đếm được in dưới dạng unsigned (không bị số âm ở ngưỡng $2^{31}$, chỉ quay vòng modulo $2^{32}$ nếu chạy cực dài). Trong `sys_lockstat()`, nếu một lock động tái sử dụng slot `< cursor` giữa hai chunk đọc, lock mới sẽ chưa có mặt ở snapshot hiện tại mà xuất hiện ở lần đọc tiếp theo.

---

## 3. Kết quả Kiểm thử và Đánh giá Thực nghiệm

Toàn bộ kết quả kiểm thử và đo lường được chạy trên môi trường đóng băng:
- **Host:** `Linux 5.10.16.3-microsoft-standard-WSL2 x86_64`
- **Compiler:** `riscv64-linux-gnu-gcc (Ubuntu 11.4.0-1ubuntu1~22.04) 11.4.0`
- **QEMU:** `QEMU emulator version 9.0.2 (Debian 1:9.0.2+ds-4ubuntu5.4~backport22.04.202506131633~ubuntu22.04.1)`
- **Formatter:** `Ubuntu clang-format version 21.1.8`

### 3.1. Bộ kiểm thử tự động `LS01`–`LS08`, Boundary, CLI và Hồi quy (Tuần 8)

Kết quả trích trực tiếp từ [`results/week8/suite_cpus4.log`](../week8/suite_cpus4.log) và [`results/week8/suite_cpus1.log`](../week8/suite_cpus1.log):

| Nhóm / Case | Lệnh kiểm thử trong QEMU | Oracle kiểm chứng | `CPUS=4` | `CPUS=1` |
|---|---|---|---:|---:|
| `BOUNDARY` | `locktest boundary` | Sai `ctl` (`999`, `-1`), `buf=NULL`, `max=-1/0`, toggle `ENABLE/DISABLE/STATUS` | PASS (1.96s) | PASS (0.75s) |
| `LS01` | `locktest ls01` | 30 `write` + 30 `read` trên 1 pipe mới cho đúng delta `acquisitions == 60` | PASS (0.82s) | PASS (0.74s) |
| `LS02` | `locktest ls02` | 100 cặp `write/read` tuần tự đơn nhân cho `acquisitions == 200`, `contended == 0`, `failed == 0` | PASS (0.92s) | PASS (0.68s) |
| `LS03` | `locktest ls03 --cpus=4\|1` | 4 worker × 200 ops (`pipe` + `sbrk` + `uptime`): `CPUS=4` bắt buộc `contended > 0` & `failed > 0`; `CPUS=1` kiểm tra `total_acq > 0` | PASS (0.94s) | PASS (0.98s) |
| `LS04` | `locktest ls04` | Toàn bộ snapshot thỏa `id != 0`, không trùng `id`, tên NUL-terminated, `contended <= acquisitions`, `failed >= contended` | PASS (0.83s) | PASS (0.85s) |
| `LS05` | `locktest ls05` | Hai pipe mới (`15` và `45` writes) và nhiều `"proc"` giữ `id` riêng biệt, không lẫn counter | PASS (0.79s) | PASS (0.80s) |
| `LS06` | `locktest ls06` | 3 writer đa nhân cập nhật liên tục song song với 150 snapshot liên tiếp: `0` bản ghi lỗi | PASS (1.06s) | PASS (1.02s) |
| `LS07` | `locktest ls07` | Delta (`10 -> 35`), reset về `0` logic (`post-reset == 12`) và 30 lượt reset xen kẽ khi 2 writer đang chạy | PASS (1.01s) | PASS (0.89s) |
| `LS08` | `locktest ls08` | Lấp đầy `192/192` slot, `dropped` tăng mà pipe thêm vẫn chạy đúng; đóng hết trả về `leak=0` và tái sử dụng slot | PASS (0.89s) | PASS (0.79s) |
| `Contention` | `locktest contention --cpus=4\|1` | Workload trình diễn tranh chấp đa nhân (`4` worker × `150` ops) | PASS (2.14s) | PASS (0.88s) |
| `CLI x 7` | `lockstat`, `--sort=acquires`, `--raw`, `--raw --sort=acquires`, `info`, `reset`, `delta 1` | Kiểm tra bảng CLI, tham số sắp xếp, định dạng máy đọc TAB-delimited (`--raw`) thỏa invariant & thứ tự sort, trạng thái registry, reset và delta 10 ticks | 7/7 PASS (0.70s–1.68s) | 7/7 PASS (0.70s–1.63s) |
| `Expected-Panic` | `echo SIMULATE_PANIC; kill 1` | Bắt `panic: init exiting` và reboot/kill QEMU an toàn không treo runner | PASS (0.73s) | PASS (0.69s) |
| `IN01` | `detect_kprof()` hook | Tự động chạy `kprof start; lockstat reset; locktest contention; kprof stop; kprof show; lockstat; echo IN01_DONE` khi có `kprof` | SKIP (chưa có `kprof`) | SKIP (chưa có `kprof`) |
| **Tổng kết** | `./test_runner.sh` | **18/18 test thực thi đạt PASS** (11 case oracle nội dung chặt + 2 case parser/sort `--raw` + 5 smoke check CLI) | **18/18 PASS** | **18/18 PASS** |

#### Kiểm thử hồi quy xv6 gốc và chất lượng biên dịch (Tuần 8)
- **Clean build 2 chế độ:** `make clean && make LOCKSTAT=0 fs.img` và `make clean && make fs.img` đều đạt `0` lỗi, `0` warning (kể cả khi kiểm tra cờ nghiêm ngặt `-Wall -Wextra -Werror -Wunused-but-set-variable -Wunused-variable -Wunused-function`).
- **Demo tự động 5 bước (`./test_runner.sh --cpus 4 --demo`, [`results/week8/demo_output.log`](../week8/demo_output.log)):** `5/5 STEPS PASS` (Boot `0.63s`, Step 1 `0.13s`, Step 2 `4.57s`, Step 3 `usertests` `31.25s` với `virtio_disk id=155` đạt `10,143` acq / `1,420` contended / `4,625,300` failed spins và `wait_lock` `327` contended, Step 4 `4.18s` với `pipe id=235` đạt `7,760` acq / `3,535` contended / `7,088,920` failed spins, Step 5 `0.30s` với `LS06` `0 corruptions` và `LS08` `dropped=0->6`, `id=5341`).
- **Demo lock contention trên `usertests -q` (`CPUS=4`, [`results/week8/usertests_lockstat.log`](../week8/usertests_lockstat.log)):** `ALL TESTS PASSED` (~127.73s), bảng contention nổi bật: `virtio_disk` (`47,073` acq, `6,599` contended, `21,192,108` failed), `proc` (đến `1,445` contended, `id=10` tới `133,396,775` failed), `wait_lock` (`23,884` acq, `1,081` contended, `20,768,982` failed), `log` (`50,572` acq, `97` contended, `417,097` failed), `kmem` (`990,984` acq, `30` contended), `bcache` (`401,670` acq, `12` contended).
- **Full `usertests` (`./test-xv6.py usertests`, [`results/week8/usertests_full.log`](../week8/usertests_full.log)):** `ALL TESTS PASSED` (gồm cả `slowtests`: `bigdir`, `manywrites`, `badwrite`, `execout`, `diskfull`, `outofinodes`).
- **`./test-xv6.py -q usertests` ([`results/week8/usertests.log`](../week8/usertests.log)):** `ALL TESTS PASSED`.
- **`./test-xv6.py crash` ([`results/week8/crash.log`](../week8/crash.log)):** `3/3 OK` (`log`, `forphan`, `dorphan`).

### 3.2. Kiểm thử Stress và Long-Stress Leak Check (Tuần 6 – Tuần 8)

Mỗi chu kỳ stress (`locktest stress`) tạo đồng thời 4 tiến trình con thực hiện hỗn hợp: `fork/exit` con cấp 2, tranh chấp `pipe` dùng chung, cấp phát/giải phóng `sbrk(4096)` (kích hoạt `kmem.lock`), đóng/mở `pipe` động (`initlock` / `unregister_lock`), đọc/ghi/xóa file (`bcache`, `itable`, `log`, `sleep lock`, `virtio_disk`), trong khi tiến trình cha đọc snapshot và ép reset xen kẽ.

| Đợt kiểm thử | Cấu hình | Quy mô thực thi | Kết quả | Khoảng thời gian / boot | Kiểm tra leak & invariant | Nguồn log |
|---|---|---|---|---|---|---|
| Stress Tuần 6 | `CPUS=4` | 10 lượt QEMU × 1 chu kỳ | **10/10 PASS** | 4.72s – 5.06s | `88–91` locks xuất bảng, `593,987–696,082` acq/lượt, all invariants OK | [`results/week6_stress/stress_cpus4.log`](../week6_stress/stress_cpus4.log) |
| Stress Tuần 6 | `CPUS=1` | 10 lượt QEMU × 1 chu kỳ | **10/10 PASS** | 4.65s – 4.87s | `89–90` locks xuất bảng, `641,777–684,776` acq/lượt, all invariants OK | [`results/week6_stress/stress_cpus1.log`](../week6_stress/stress_cpus1.log) |
| Long-Stress Tuần 8 | `CPUS=4` | 10 lượt QEMU × 3 chu kỳ (**30 chu kỳ**) | **10/10 boots, 30/30 cycles PASS** | 13.06s – 15.69s | `reg_active=156/192` ổn định mọi chu kỳ, **`leak=0`**, **`dropped=0`**; ghi nhận tối đa `791` contended / `4,367,117` failed ở Boot 10 Cycle 1 | [`results/week8/long_stress_cpus4.log`](../week8/long_stress_cpus4.log) |
| Long-Stress Tuần 8 | `CPUS=1` | 10 lượt QEMU × 3 chu kỳ (**30 chu kỳ**) | **10/10 boots, 30/30 cycles PASS** | 12.81s – 13.11s | `reg_active=156/192` ổn định mọi chu kỳ, **`leak=0`**, **`dropped=0`**, `contended=0`, `failed=0` | [`results/week8/long_stress_cpus1.log`](../week8/long_stress_cpus1.log) |

Kết quả 60 chu kỳ long-stress trên `CPUS=4` và `CPUS=1` (cùng 60 chu kỳ tương tự ở Tuần 7) khẳng định cơ chế `unregister_lock()` trước `kfree()` ở `pipe.c` không làm rò rỉ bất kỳ slot nào trong `lock_registry` và không để `dropped` tăng bất thường dưới tải đồng thời.

### 3.3. Đánh giá Overhead (%) và Phân tích nhiễu QEMU TCG

Phép đo thực hiện ở Tuần 7 trên commit `92c7c9e` ([`results/week7/overhead_report.md`](../week7/overhead_report.md), [`results/week7/overhead_benchmark.log`](../week7/overhead_benchmark.log)): **7 lần đo xen kẽ** cho mỗi điểm (kèm 1 lượt warmup loại bỏ trước mỗi pha biên dịch), sử dụng `time.perf_counter()` trên cặp mốc `[BENCH_START]`–`[BENCH_END]` để loại bỏ thời gian boot QEMU. Công thức tính: `(T_config - T_baseline) / T_baseline × 100%`.

| Nhóm Workload | Cấu hình | Wall Mean ± SD (ms) | Median (ms) | Overhead Mean vs `LOCKSTAT=0` | Overhead Med vs `LOCKSTAT=0` | Overhead Mean vs Runtime Off | Acquires / Contended / Snaps (TB) |
|---|---|---:|---:|---:|---:|---:|---|
| Light (`CPUS=1`, 8000 ops) | Compile Baseline (`LOCKSTAT=0`) | 1832.1 ± 34.2 | 1828.8 | 0.00% (base) | 0.00% (base) | — | 0 / 0 / 0 |
| Light (`CPUS=1`, 8000 ops) | Runtime Disabled (`CTL_DISABLE`) | 1805.9 ± 12.8 | 1800.8 | -1.43% | -1.53% | 0.00% | 0 / 0 / 0 |
| Light (`CPUS=1`, 8000 ops) | Lockstat Enabled (`CTL_ENABLE`) | 1859.4 ± 65.0 | 1849.0 | **+1.49%** | **+1.11%** | **+2.96%** | 1,151,312 / 0 / 0 |
| Light (`CPUS=4`, 8000 ops) | Compile Baseline (`LOCKSTAT=0`) | 1900.5 ± 34.7 | 1884.7 | 0.00% (base) | 0.00% (base) | — | 0 / 0 / 0 |
| Light (`CPUS=4`, 8000 ops) | Runtime Disabled (`CTL_DISABLE`) | 1829.2 ± 29.0 | 1820.7 | -3.76% | -3.39% | 0.00% | 0 / 0 / 0 |
| Light (`CPUS=4`, 8000 ops) | Lockstat Enabled (`CTL_ENABLE`) | 1910.8 ± 36.1 | 1909.2 | **+0.54%** | **+1.30%** | **+4.46%** | 1,153,987 / 36 / 0 |
| Contended (`CPUS=4`, 4×4000 ops) | Compile Baseline (`LOCKSTAT=0`) | 2280.6 ± 59.6 | 2271.2 | 0.00% (base) | 0.00% (base) | — | 0 / 0 / 0 |
| Contended (`CPUS=4`, 4×4000 ops) | Runtime Disabled (`CTL_DISABLE`) | 2151.3 ± 93.1 | 2129.6 | -5.67% | -6.23% | 0.00% | 0 / 0 / 0 |
| Contended (`CPUS=4`, 4×4000 ops) | Lockstat Enabled (`CTL_ENABLE`) | 2253.8 ± 72.1 | 2226.2 | **-1.17%** | **-1.98%** | **+4.76%** | 2,839,863 / 3,755 / 0 |
| Contended (`CPUS=4`, 4×4000 ops) | Lockstat + Periodic Reader | 2237.5 ± 53.2 | 2237.9 | **-1.89%** | **-1.46%** | **+4.00%** | 2,843,611 / 3,795 / 168 |

#### Nhận xét kỹ thuật về sai số và nhiễu QEMU TCG
1. **Giải thích các mức âm `-1.17%` đến `-5.67%` khi so giữa hai binary (`LOCKSTAT=0` và `LOCKSTAT=1`):** Cần nêu chính xác là `kernel/spinlock.h` **không** bọc `#ifndef LOCKSTAT_NO_INST`, tức kích thước `struct spinlock` ở cả hai chế độ vẫn giữ nguyên (+28 bytes so với stock xv6 `4ded343`). Cờ `-DLOCKSTAT_NO_INST` chỉ loại bỏ phần thân mã instrumentation trong `kernel/spinlock.c`, làm code path `acquire()` ngắn hơn, thay đổi kích thước/alignment mã máy của hàm và dẫn đến cách QEMU TCG sinh/lưu *Translation Block (TB)* khác nhau, cộng thêm dao động bộ lập lịch luồng trên host WSL2 (`SD = 12.8–93.1 ms`, tương đương `0.7%–4.3%` của ~`1.8–2.3 s`). Do đó không kết luận toolkit "nhanh hơn" baseline. Toàn bộ số liệu 70 lượt benchmark ở trên được đo tại Tuần 7 trên commit `92c7c9e` (`results/week7/overhead_report.md`).
2. **Chi phí thực chất trên cùng một binary (`CTL_ENABLE` vs `CTL_DISABLE`):** Khi cố định đúng một binary `LOCKSTAT=1` để triệt tiêu sai khác layout/TB của QEMU TCG, chi phí bật đếm và seqlock (`__ATOMIC_SEQ_CST` + `__ATOMIC_RELEASE`) là **+2.96%** (Light `CPUS=1`), **+4.46%** (Light `CPUS=4`) và **+4.76%** (Contended `CPUS=4` với ~`2.84` triệu lượt `acquire()`).
3. **Chi phí luồng đọc định kỳ (`Contended + Reader`):** Khi tiến trình thứ 5 gọi `sys_lockstat()` khoảng `168` lần trong ~`2.24 s` (~`75` snapshot/giây) đồng thời kiểm tra toàn bộ invariant, chênh lệch thời gian so với lúc bật không có reader là `-0.72%` theo Mean / `+0.52%` theo Median — nằm hoàn toàn trong dải nhiễu chuẩn, cho thấy thiết kế seqlock không khóa và nhả `reg_lock` theo từng chunk 8 phần tử không gây nghẽn đáng kể cho các worker.

---

## 4. Contribution Statement — Nguyễn Tuấn Việt (`viet241129`, MSSV `20233713`)

### 4.1. Tổng hợp đầu việc và phạm vi phụ trách
Theo phân công của nhóm, Việt chịu trách nhiệm chính cho hai trụ cột:
1. **Module Lock Statistics (`lockstat`):** Thiết kế và triển khai bộ đếm per-lock, `lock_registry` hữu hạn với `id` duy nhất, `reg_lock` chống đệ quy, seqlock `stat_seq`, cơ chế `unregister_lock()` chống UAF, reset theo baseline-delta, chunked `copyout()`, bật/tắt 2 tầng (compile-time & runtime), hai syscall `SYS_lockstat`/`SYS_lockstat_ctl`, console shortcut `Ctrl-L` và công cụ CLI `user/lockstat.c`.
2. **Hệ thống Kiểm thử Tự động, Stress, Benchmark & CI QEMU:** Xây dựng toàn bộ chương trình test `user/locktest.c` (`BOUNDARY`, `LS01`–`LS08`, `contention`, `pulse`, `stress`, `longstress`, `bench`), viết runner một lệnh `test_runner.sh`/`test_runner.py` (hỗ trợ `CPUS=1/4`, expected-panic reboot check, hook `IN01` tự động nhận diện `kprof`, benchmark tự sinh bảng Markdown) và thiết lập/duy trì workflow GitHub Actions `.github/workflows/lockstat_ci.yml`.

### 4.2. Bảng tệp phụ trách trên nhánh `feature/lockstat`

Tổng quy mô đóng góp trên nhánh `feature/lockstat` so với merge-base `4ded343` (theo `git diff --stat 4ded343..HEAD`, gồm cả phần tài liệu chung nhóm khởi tạo đầu kỳ): `34` tệp thay đổi, `+5,056 / -37` dòng, trong đó các tệp kỹ thuật của Việt gồm:

| Nhóm | Tệp | Nội dung đóng góp của Việt |
|---|---|---|
| Kernel Spinlock & Registry | `kernel/spinlock.h`, `kernel/spinlock.c` | Mở rộng `struct spinlock`; `lock_registry` (`192` slot), `reg_lock`, `read_raw_counters()`, `initlock()`, `unregister_lock()`, `lockstat_read_chunk()`, `lockstat_reset()`, `lockstat_set_enabled()`/`is_enabled()`, cập nhật seqlock trong `acquire()`, `printalllockstat()` |
| Kernel Syscall & Hooks | `kernel/types.h`, `kernel/syscall.h`, `kernel/syscall.c`, `kernel/sysproc.c`, `kernel/defs.h`, `kernel/pipe.c`, `kernel/console.c` | `struct lockstat` & `LOCKSTAT_CTL_*`; `SYS_lockstat` (`27`), `SYS_lockstat_ctl` (`25`); `sys_lockstat()` chunked `copyout()` & kiểm tra biên; `unregister_lock()` trong `pipealloc()`/`pipeclose()`; phím tắt `Ctrl-L` |
| User CLI & Tests | `user/user.h`, `user/usys.pl`, `user/lockstat.c`, `user/locktest.c` | Khai báo syscall user-space; công cụ CLI `lockstat` (`--raw`, `--sort=contended/acquires`, `info`, `reset`, `delta`, `enable/disable`, `--help`); suite `LS01`–`LS08`, `boundary`, `contention`, `pulse`, `stress`, `longstress`, `bench` |
| Build, Runner & CI | `Makefile`, `test_runner.sh`, `test_runner.py`, `.github/workflows/lockstat_ci.yml` | Thêm `UPROGS` (`_locktest`, `_lockstat`) và biến `LOCKSTAT=0/1`; runner tự động kiểm thử/stress/demo 5 bước/benchmark; hook `IN01` (`; echo IN01_DONE`); pipeline CI QEMU đa cấu hình |
| Tài liệu & Bằng chứng | `README.md`, `docs/design.md`, `docs/api.md`, `docs/handoff.md`, `results/week6_stress/`, `results/week7/`, `results/week8/`, `results/week9/` | Đặc tả kiến trúc/API, nhật ký bàn giao, lưu trữ raw logs (`usertests_lockstat.log`, `usertests_full.log`, ...) + `SHA256SUMS` (`0` warning) và bộ tài liệu demo/Q&A Tuần 9 |

### 4.3. Lịch sử Commit, Pull Request `#1` và Minh chứng CI

Tất cả các commit phát triển module `lockstat` được thực hiện trên nhánh `feature/lockstat` gắn với **PR `#1`** (nhắm vào nhánh `main`), có các tag sao lưu sạch theo từng tuần:

| Giai đoạn | Commit / Tag chính | Nội dung kỹ thuật cốt lõi |
|---|---|---|
| Tuần 1–2 | `4ea80be` .. `61b4023` | Prototype counter `spinlock`, syscall `lockstat` ban đầu, bộ đếm atomic không ghi chung lúc spin, runner thử nghiệm đầu tiên (`7ecf254`, `a985f96`) và chuẩn hóa format CI |
| Tuần 3 | `4a79e16` | Hoàn thiện `lock_registry` sơ bộ (mức `128` slot) và bộ test ban đầu |
| Tuần 4 | `4ddab0c` .. `cec28ff` (`backup-week4-clean`) | Xây dựng CLI `user/lockstat.c` (`--sort=acquires`, `reset`, `delta`), `SYS_lockstat` (`27`), expected-panic runner trên QEMU và sửa workflow CI (`e64fc1e`) |
| Tuần 5 (Checkpoint) | `f2ce04b` (`backup-week5-clean`) | Thêm `unregister_lock()` gắn vào `pipeclose()`/`pipealloc()`, kiểm tra biên `max < 0`, `CPUS=1`/`CPUS=4` contention test, xuất artifact CI Tuần 5 |
| Tuần 6 | `92c7c9e` (`backup-week6-clean`) | Nâng `MAX_REG_LOCKS` lên `192`, thêm `id` duy nhất, `reg_lock`, `stat_seq` seqlock, baseline-delta `base_*`, chunked `copyout()`, toàn bộ oracle `LS01`–`LS08`, hook `IN01`, stress runner `10x` (`results/week6_stress/`) |
| Tuần 7 | `48aa15a`, `6c63314` (`backup-week7-clean`) | Cờ compile-time `LOCKSTAT=0/1`, runtime `LOCKSTAT_CTL_ENABLE/DISABLE/STATUS`, `longstress` 30 chu kỳ `leak=0`, `--demo` 4 bước, `--bench` 7 lần xen kẽ (`results/week7/`), sửa cảnh báo `-Wunused-but-set-variable` |
| Tuần 8 (Code freeze) | Working tree sau `6c63314` | Cleanup code/warning cho cả `LOCKSTAT=0` & `LOCKSTAT=1`, dùng `%u` cho `uint`, thêm `--raw` TAB-delimited (`lockstat.c`), sửa hậu kiểm `IN01` (`; echo IN01_DONE`) và bước `usertests` trong `--demo` (`test_runner.py`), xóa `llvm.sh`, hoàn tất `docs/`, `README.md`, `results/week8/` (gồm `usertests_lockstat.log`, `usertests_full.log`, `SHA256SUMS`) và cập nhật `.github/workflows/lockstat_ci.yml` |

**Minh chứng Pipeline CI QEMU ([`.github/workflows/lockstat_ci.yml`](../../.github/workflows/lockstat_ci.yml)):**
- Chạy tự động trên mỗi lần push/PR với nhánh `feature/lockstat` và `main` trên `ubuntu-latest` (`gcc-riscv64-linux-gnu`, `qemu-system-riscv`, `clang-format`, `python3`, `bc`).
- Thực hiện tuần tự: (1) Kiểm tra `make fmt`; (2) Clean build cả `LOCKSTAT=0` và `LOCKSTAT=1`; (3) Chạy `CPUS=4` và `CPUS=1` full suite (`18/18 PASS`); (4) Chạy `long-stress` smoke `3×2` chu kỳ trên `CPUS=4` & `CPUS=1`; (5) Chạy overhead smoke benchmark 3 runs và `--demo` 5 bước (gồm `usertests`); (6) Lưu artifact `lockstat-week8-ci-results` (`retention-days: 14`).
- Song song đó, [`.github/workflows/test.yml`](../../.github/workflows/test.yml) của repo gốc kiểm tra build trên cả `ubuntu` và `macos-latest` (`riscv64-elf-gcc`) cùng `./test-xv6.py usertests` và `./test-xv6.py crash`.
