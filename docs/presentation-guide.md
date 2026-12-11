# TỔNG HỢP KIẾN THỨC, KỊCH BẢN DEMO & Q&A THUYẾT TRÌNH

**Đề tài 3 (`26103` — ★★):** *Kernel Debugging and Observability Toolkit on xv6-riscv*  
**Nhóm thực hiện:** Nguyễn Anh Tú (`20233691` — Nhóm trưởng), Trần Thái Sơn (`20233625`), Nguyễn Tuấn Việt (`20233713`)  
**Nhánh / Tag:** `main` (`af11767`, `tag: final`)

---

## Phần 1. Tổng quan đề tài & Kiến trúc tích hợp

### 1.1. Bức tranh toàn cảnh 3 sản phẩm cốt lõi
Hệ điều hành `xv6-riscv` gốc thiếu công cụ quan sát nội tại khi kernel gặp sự cố hoặc chạy chậm trên đa nhân. Nhóm xây dựng bộ công cụ gồm 3 module độc lập nhưng liên kết chặt chẽ trên cùng kernel:

| Thành viên | Module | Mục tiêu giải quyết | Syscall mới | Công cụ / Test chính |
|---|---|---|---|---|
| **Trần Thái Sơn** | **Stack Backtrace & Embedded Symbol Table** | In vết ngăn xếp có tên hàm ngay khi kernel `panic()`, đối chiếu khớp `addr2line` | `SYS_bttest (23)`<br>`SYS_panic_test (24)` | `bttest`, `panic_test`, `tools/gen_ksym.py`, `tools/verify_ksym.py` |
| **Nguyễn Anh Tú** | **Timer-driven Sampling Profiler (`kprof`)** | Lấy mẫu PC định kỳ theo ngắt timer để tìm điểm nóng (hot spot) CPU ở kernel & user | `SYS_kprof (26)` | `kprof`, `kproftest` (15 cases), `kbench`, `scripts/run_kprof_tests.py` |
| **Nguyễn Tuấn Việt** | **Lock Statistics (`lockstat`) & Runner/CI** | Đếm lượt giữ lock và mức độ tranh chấp (`contended`, `failed_attempts`) từng spinlock | `SYS_lockstat_ctl (25)`<br>`SYS_lockstat (27)` | `lockstat`, `locktest`, `scripts/test_runner.sh` / `.py`, GitHub CI |

### 1.2. Cách 3 module liên kết với nhau
- **Tích hợp symbol table giữa Sơn và Tú:** `kprof` lưu địa chỉ `pc` thô trong ngắt timer (để giữ đường ngắt $O(1)$), sau đó ở user space khi chạy `kprof top`, `kprof fn`, `kprof dump`, công cụ gọi `kprof(KPROF_CMD_SYM, ...)` để kernel tra cứu `ksym_lookup()` của Sơn, đổi địa chỉ hex sang `tên_hàm+offset`. Riêng mẫu `is_user == 1` **tuyệt đối không** tra bảng symbol kernel.
- **Tích hợp kiểm thử 3 chiều (`IN01`):** Trong `scripts/test_runner.py`, kịch bản `IN01` chạy đồng thời cả 3 công cụ trong cùng một phiên QEMU (`kprof start` → `lockstat reset` → `locktest contention` → `kprof stop` → `kprof top` → `lockstat` → `bttest`).
- **Chuẩn biên dịch & Code style chung:** Kernel dùng `printk(...)` (`kernel/printk.c`), toàn bộ mã nguồn C format qua `make fmt` (`clang-format`), compile với `-Wall -Werror -fno-omit-frame-pointer`.

---

## Phần 2. Giải thích bản chất kỹ thuật từng module

### 2.1. Module 1 — Frame-pointer Backtrace & Embedded Symbol Table (Sơn)

#### A. Stack walker (`kernel/backtrace.c`)
- **Nguyên lý RISC-V Frame Pointer (`s0`):** Khi compile với `-fno-omit-frame-pointer` (có sẵn trong `Makefile`), compiler sinh prologue lưu `ra` và `s0` cũ ngay dưới đỉnh frame hiện tại:
  - `frame[-1]` (`fp - 8`): `return_address` (`ra`) — địa chỉ quay về của hàm gọi.
  - `frame[-2]` (`fp - 16`): `previous_fp` — frame pointer của hàm cha.
- **Kiểm tra an toàn trước khi dereference (tránh double panic):**
  - Mỗi kernel stack trong xv6 nằm gọn trong **1 trang 4 KB** (`PGSIZE`): `stack_bottom = r_sp() & ~(PGSIZE - 1)`, `stack_top = stack_bottom + PGSIZE`.
  - `backtrace_frame_valid()`: yêu cầu `fp >= stack_bottom + 16`, `fp < stack_top`, và chia hết cho 8 (`(fp & 7) == 0`).
  - `backtrace_link_valid()`: yêu cầu `previous_fp > fp` (stack mọc xuống, khi đi ngược về hàm cha địa chỉ phải tăng dần) và `previous_fp` cũng hợp lệ. Dừng ngay nếu `ra == 0` hoặc link hỏng → đảm bảo vòng lặp luôn hữu hạn, không bao giờ dereference con trỏ rác khi `panic()`.
- **Tại sao tra cứu `return_address - 1`?**
  - Kiến trúc `rv64gc` có cả lệnh gọi **4 byte** (`jal`/`jalr`) và lệnh nén **2 byte** (`c.jalr`/`c.jal`). `ra` trỏ tới lệnh *kế tiếp* sau lệnh gọi (nếu lệnh gọi nằm ở cuối hàm được gọi, `ra` có thể rơi sang đầu hàm khác). Trừ cố định `4` sẽ sai với lệnh nén `2` byte, còn trừ `1` byte luôn rơi chính xác vào bên trong lệnh gọi của hàm cha.

#### B. Embedded Symbol Table & 2-pass Link (`kernel/ksym.c`, `kernel/kernel.ld`, `tools/`)
- **Vấn đề tự tham chiếu (Address Drift):** Muốn nhúng bảng symbol vào chính file `kernel/kernel`, ta cần biết địa chỉ của các hàm trước khi link, nhưng nhúng bảng symbol lại có thể làm thay đổi kích thước và dịch chuyển địa chỉ hàm sau khi link.
- **Giải pháp 2-pass link + Đặt `.ksym` ở cuối image:**
  1. Trong `kernel/kernel.ld`, section `.ksym` được đặt **sau `.text`, `.rodata`, `.data`, `.bss`** (ngay trước `end = .`). Nhờ đó kích thước của `.ksym` không làm xê dịch địa chỉ các hàm nằm phía trên nó.
  2. **Pass 1:** Link `$(OBJS)` với `ksymtab_stub.o` tạo `kernel/kernel.base`.
  3. Chạy `tools/gen_ksym.py kernel/kernel.base -o kernel/ksymtab.S` rút trích toàn bộ symbol `STT_FUNC` (có `size > 0`, sắp tăng dần theo `addr`, lọc trùng địa chỉ đầu) tạo bảng `struct ksym { uint64 addr; uint64 size; const char *name; }`.
  4. **Pass 2:** Biên dịch `kernel/ksymtab.S` thành `ksymtab.o` rồi link ra `kernel/kernel` cuối cùng.
  5. **Xác minh tự động trong `Makefile`:** Sau mỗi lần link, `gen_ksym.py kernel/kernel.base --verify kernel/kernel` kiểm tra **0 drift**, và `verify_ksym.py kernel/kernel` kiểm tra toàn vẹn header ELF64 little-endian, section `.ksym` (`SHT_PROGBITS`), thứ tự tăng dần và chuỗi tên hàm (211 symbols).
- **Tra cứu `ksym_lookup()`:** Dùng **Binary Search** trực tiếp trên mảng `ksym_table[]` trong RAM ($O(\log N)$), kiểm tra `addr >= symbol->addr` và `addr - symbol->addr < symbol->size`, không cấp phát bộ nhớ, không khóa lock, hoàn toàn an toàn khi kernel đang `panic()`.

---

### 2.2. Module 2 — Timer-driven Sampling Profiler (`kprof`, Tú)

#### A. Đường lấy mẫu trong Timer Interrupt (`kernel/trap.c`, `kernel/kprof.c`)
- **Điểm hook chính xác:** Trong `usertrap()` và `kerneltrap()` của `kernel/trap.c`, khi `which_dev == 2` (timer interrupt):
  - Ở `usertrap()`: gọi `kprof_sample(p->trapframe->epc, 1)` **trước `yield()`** — lấy PC user bị ngắt lưu trong `trapframe->epc`.
  - Ở `kerneltrap()`: gọi `kprof_sample(sepc, 0)` **trước `yield()`** — dùng biến cục bộ `sepc` đã đọc từ đầu `kerneltrap()` trước khi `yield()`/`swtch()` có thể làm thay đổi thanh ghi CSR.
- **Thiết kế Per-CPU Buffer (Lock-free trong đường ngắt):**
  - Mỗi CPU sở hữu vùng đệm riêng `kcpu[cpuid()]` được căn chỉnh cache-line (`__attribute__((aligned(64)))`), sức chứa `KPROF_PER_CPU = 256` mẫu.
  - Vì mỗi CPU chỉ tự ghi vào slot của chính mình khi đang trong ngắt timer (đã tắt ngắt), đường `kprof_sample()` **không dùng bất kỳ spinlock nào, không `kalloc()`, không `printk()`, không gọi `ksym_lookup()`**. Thời gian thực thi là hằng số $O(1)$.
  - Nếu `count >= kprof_limit`: tăng `dropped` thay vì ghi đè hoặc ghi tràn mảng.
  - **Bất biến (Invariant) khi dừng:** `recorded + dropped == kernel_samples + user_samples`.

#### B. Đồng bộ hóa & Quiescent Stop
- **Vấn đề race khi `STOP` và `RESET`:** Khi user gọi `kprof stop`, một CPU khác có thể đang chạy dở giữa hàm `kprof_sample()`. Nếu `reset` ngay sau `stop`, dữ liệu có thể bị xé hoặc mất đồng bộ.
- **Giải pháp:**
  - Đầu `kprof_sample()` bật `__atomic_store_n(&c->busy, 1, __ATOMIC_SEQ_CST)` *trước* khi đọc `kprof_running` (`__ATOMIC_SEQ_CST`), cuối hàm hạ `busy = 0` (`__ATOMIC_RELEASE`).
  - `kprof_stop()` đặt `kprof_running = 0` (`__ATOMIC_SEQ_CST`) rồi **chờ mọi CPU có `busy == 0`** (`__ATOMIC_ACQUIRE`) → đảm bảo trạng thái tĩnh hoàn toàn (quiescent) trước khi trả về.
  - Các thao tác điều khiển (`START`, `STOP`, `RESET`, `STATUS`, `READ`) được tuần tự hóa bằng `sleeplock kprof_ctl` (hợp lệ khi `copyout()` ra user space, và **không bao giờ** bị lấy trong ngắt). `KPROF_CMD_RESET` từ chối trả `-1` nếu profiler vẫn đang chạy.

#### C. Ranh giới User PC vs Kernel PC & Giới hạn của Sampling
- **Phân tách địa chỉ:** `kprof_sym` (`KPROF_CMD_SYM`) kiểm tra `sym.pc >= KERNBASE` rồi mới gọi `ksym_lookup()`. Mẫu từ user space (`is_user == 1`) luôn gắn `pid` và in `<user>`, không bao giờ giải mã nhầm bằng bảng symbol kernel.
- **Các giới hạn cần giải thích trung thực nếu thầy hỏi:**
  1. Tỷ lệ `%` tính trên `recorded` samples là **ước lượng phân bố mẫu timer** (~100 ms/tick trên QEMU xv6), không phải số lần gọi hàm hay CPU cycle tuyệt đối.
  2. **Sampling bias:** Đoạn code tắt ngắt (`push_off()` như giữ spinlock dài) sẽ trì hoãn ngắt timer đến khi `pop_off()`, khiến mẫu có xu hướng dồn vào ngay sau lệnh `release()`/`pop_off()`.
  3. **Giải thích số liệu Benchmark `io 20` (`results/kprof/bench/summary.csv`):**
     - Với `cpu 500` (~10 ticks) và `sys 50` (~7 ticks), chênh lệch giữa `stock`, `prof-off` và `prof-on` chỉ quanh `-5.9%` đến `+2.1%` (nằm trong sai số 1 tick).
     - Riêng `io 20` thời gian chạy rất ngắn (`2.4–5.2 ticks`), mỗi tick là `100 ms` nên chỉ cần chênh 1–2 ticks (do nhiễu host hoặc do bản build tích hợp đang bật sẵn `lockstat` trên các lock I/O như `bcache`, `log`, `virtio_disk`) là tỷ lệ phần trăm nhảy lên `+52.9%`/`+66.7%`. Quan trọng: `prof-on` (`3.8` ticks trên 1 CPU, `4.6` ticks trên 4 CPU) không hề chậm hơn `prof-off` (`4.0` và `5.2` ticks).

---

### 2.3. Module 3 — Lock Statistics (`lockstat`, Việt)

#### A. Định nghĩa Metric & Vị trí đếm (`kernel/spinlock.c`)
- **Phạm vi:** Đo **spinlock** (đọc `acquire()`/`initlock()`/`unregister_lock()`), không tự ý đếm sleeplock làm sai ngữ nghĩa.
- **3 metric chuẩn:**
  - `acquisitions`: số lần chiếm lock thành công.
  - `contended_acquisitions`: số lần chiếm lock mà phải chờ ít nhất 1 lần thử thất bại (`spins > 0`).
  - `failed_attempts`: tổng số vòng lặp thử `__sync_lock_test_and_set` thất bại trước khi lấy được lock (**không** gọi đây là thời gian chờ hay CPU cycles).
- **Tối ưu cache-line / single-writer:** Trong khi spin chờ lock, CPU chỉ tăng biến cục bộ `spins` trên thanh ghi/stack. Chỉ **sau khi đã giữ được `lk->locked`** (tức là duy nhất 1 CPU đang sở hữu lock đó) mới cập nhật các trường counter của `struct spinlock` → loại bỏ hoàn toàn race giữa nhiều writer.

#### B. Đồng bộ Reader Lock-free (Seqlock) & Baseline-Delta Reset
- **Vấn đề:** Khi user gọi `lockstat` đọc bảng thống kê, ta không thể dừng toàn bộ hệ thống hay khóa từng spinlock đang hoạt động.
- **Seqlock (`stat_seq`):**
  - Writer (trong `acquire()`, sau khi đã giữ lock): tăng `stat_seq` thành số **lẻ** (`seq + 1`, `__ATOMIC_SEQ_CST`), ghi `acquisitions`, `contended_acquisitions`, `failed_attempts`, rồi tăng `stat_seq` thành số **chẵn** (`seq + 2`, `__ATOMIC_RELEASE`).
  - Reader (`read_raw_counters()`): đọc `s1 = stat_seq`; nếu lẻ thì lặp lại; đọc 3 counter; đọc `s2 = stat_seq`; nếu `s1 != s2` hoặc lẻ thì đọc lại → đảm bảo luôn lấy được bộ 3 số liệu nhất quán của cùng 1 lock tại một thời điểm mà không cần khóa lock đó.
- **Reset bằng Baseline-Delta:** Thay vì ghi thẳng `0` vào các counter (sẽ race với writer đang giữ lock), `lockstat_reset()` chỉ đọc snapshot hiện tại lưu vào `base_acq`, `base_cont`, `base_fail` dưới `reg_lock`. Khi đọc trả về `raw - base` (an toàn với wrap-around unsigned 32-bit).
- **Registry & Chống đệ quy:**
  - Mảng `lock_registry[MAX_REG_LOCKS = 192]` lưu con trỏ `struct spinlock *lk` và `id` tự tăng duy nhất (nhiều lock trùng tên như `"pipe"` hay `"proc"` vẫn phân biệt được nhờ `id`). Khi pipe bị hủy, `pipeclose()` gọi `unregister_lock()` để giải phóng slot, tránh rò rỉ slot và dangling pointer.
  - Bảo vệ `lock_registry` bằng `reg_lock` riêng (`reg_acquire`/`reg_release` dùng `push_off()` + `__sync_lock_test_and_set`), **không** đi qua `acquire()` để tránh đệ quy vô tận.
  - `sys_lockstat()` đọc từng chunk `LOCKSTAT_CHUNK = 8` phần tử (giải phóng `reg_lock` trước khi `copyout()` ra user space).
- **Cơ chế tắt/bật & Overhead (`results/lockstat/bench/overhead_report.md`):**
  - Compile-time: `make LOCKSTAT=0` bật `-DLOCKSTAT_NO_INST` loại bỏ toàn bộ instrumentation (làm baseline chuẩn).
  - Runtime: `lockstat disable` / `enable` (`LOCKSTAT_CTL_DISABLE`/`ENABLE`).
  - Trên benchmark 7 lượt/điểm: tải nhẹ (`light`) overhead trung bình chỉ **+1.49%** (`CPUS=1`) và **+0.54%** (`CPUS=4`) so với `LOCKSTAT=0`; thêm reader đọc định kỳ ~168 snapshots gần như không làm chậm worker (`2237.5 ms` vs `2253.8 ms`).

---


