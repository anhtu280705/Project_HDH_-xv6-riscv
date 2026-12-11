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
| **Nguyễn Tuấn Việt** | **Lock Statistics (`lockstat`) & Runner/CI** | Đếm lượt giữ lock và mức độ tranh chấp (`contended`, `failed_attempts`) từng spinlock | `SYS_lockstat_ctl (25)`<br>`SYS_lockstat (27)` | `lockstat`, `locktest`, `test_runner.sh` / `test_runner.py`, GitHub CI |

### 1.2. Cách 3 module liên kết với nhau
- **Tích hợp symbol table giữa Sơn và Tú:** `kprof` lưu địa chỉ `pc` thô trong ngắt timer (để giữ đường ngắt $O(1)$), sau đó ở user space khi chạy `kprof top`, `kprof fn`, `kprof dump`, công cụ gọi `kprof(KPROF_CMD_SYM, ...)` để kernel tra cứu `ksym_lookup()` của Sơn, đổi địa chỉ hex sang `tên_hàm+offset`. Riêng mẫu `is_user == 1` **tuyệt đối không** tra bảng symbol kernel.
- **Tích hợp kiểm thử 3 chiều (`IN01`):** Trong `test_runner.py`, kịch bản `IN01` chạy đồng thời cả 3 công cụ trong cùng một phiên QEMU (`kprof start` → `lockstat reset` → `locktest contention` → `kprof stop` → `kprof top` → `lockstat` → `bttest`).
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
  3. **Giải thích số liệu Benchmark `io 20` (`results/kprof-bench/summary.csv`):**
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
- **Cơ chế tắt/bật & Overhead (`results/week7/overhead_report.md`):**
  - Compile-time: `make LOCKSTAT=0` bật `-DLOCKSTAT_NO_INST` loại bỏ toàn bộ instrumentation (làm baseline chuẩn).
  - Runtime: `lockstat disable` / `enable` (`LOCKSTAT_CTL_DISABLE`/`ENABLE`).
  - Trên benchmark 7 lượt/điểm: tải nhẹ (`light`) overhead trung bình chỉ **+1.49%** (`CPUS=1`) và **+0.54%** (`CPUS=4`) so với `LOCKSTAT=0`; thêm reader đọc định kỳ ~168 snapshots gần như không làm chậm worker (`2237.5 ms` vs `2253.8 ms`).

---

## Phần 3. Kịch bản Demo Live 5–7 phút trước thầy

### Bước 1: Chứng minh Clean Build & Xác minh Symbol Table (trên Terminal Host)
```bash
cd ~/BTL/Project_HDH_-xv6-riscv
make clean && make -j4 kernel/kernel fs.img
make test-ksym
```
*Chỉ cho thầy thấy:*
- Build 2-pass (`kernel.base` → `gen_ksym.py` sinh `ksymtab.S` → `kernel/kernel`), thông báo `verify_ksym.py: Symbol verifier: PASS (211 symbols checked)` và `make test-ksym` đạt **12/12 checks PASS**.

### Bước 2: Khởi động xv6 trên QEMU đa nhân & Demo Backtrace + Profiler + Lockstat
```bash
make CPUS=4 qemu
```
Bên trong shell `$` của xv6, chạy lần lượt các lệnh sau:

1. **Demo Backtrace (`bttest`):**
   ```sh
   bttest
   ```
   *Giải thích:* In chuỗi call chain `backtrace_level2 -> backtrace_level1 -> sys_bttest -> syscall -> usertrap` kèm tên hàm+offset, cùng `backtrace_validation_test: PASS` và `ksym_test: PASS`.
   *(Sau buổi demo hoặc ở Terminal 2, có thể chạy `riscv64-linux-gnu-addr2line -e kernel/kernel -f -i <addr>` từ `kernel/kernel.asm` để đối chiếu.)*

2. **Demo Sampling Profiler (`kprof`):**
   ```sh
   kprof reset
   kprof start
   kbench cpu 500
   kprof stop
   kprof fn
   kprof top 5
   ```
   *Giải thích:*
   - `kprof fn` gom theo tên hàm (thấy `<user>` hoặc các hàm kernel được giải mã từ bảng symbol của Sơn).
   - Muốn thấy hot loop **trong kernel**, chạy `kproftest` (case `KP06` dùng `kprof_spin` đạt ~100% own kernel ticks trong dải PC `[kprof_spin_begin, kprof_spin_end)`):
     ```sh
     kproftest
     ```
     *Kết quả:* `kproftest: 15/15 PASS`.

3. **Demo Lock Contention (`lockstat` với `locktest` và `usertests -q`):**
   ```sh
   lockstat reset
   locktest contention --cpus=4
   lockstat
   lockstat info
   ```
   *Hoặc demo trên workload chuẩn của xv6 (`usertests -q`):*
   ```sh
   lockstat reset
   usertests -q
   lockstat
   ```
   *Giải thích:* Thấy rõ `ALL TESTS PASSED` không lỗi/panic, đồng thời `lockstat` xếp hạng các lock tranh chấp nhiều nhất (`proc`, `wait_lock`, `log`, `kmem`, `ftable`, `bcache`, ...) với 3 cột `ACQUIRES`, `CONTENDED`, `FAILED_SPINS`.

4. **Demo Expected Panic (CHẠY CUỐI CÙNG vì `panic` sẽ treo hệ thống):**
   ```sh
   panic_test
   ```
   *Giải thích:* Kernel in `panic: backtrace panic test` kèm `Kernel backtrace: panic+0x... -> sys_panic_test+0x... -> syscall+0x... -> usertrap+0x...`. Thoát QEMU bằng `Ctrl-A` rồi `X`.

### Bước 3: Demo Bộ test tự động 1 lệnh trên Host (nếu thầy yêu cầu xem CI / Automation)
```bash
CPUS=4 ./test_runner.sh
```
*Kết quả:* Chạy tuần tự `LS01–LS08`, CLI, Expected-Panic auto-reboot QEMU, và `IN01` tích hợp 3 module → `17/17 PASS`.

---

## Phần 4. Bộ câu hỏi Q&A trọng tâm thầy hay hỏi

1. **Hỏi: Tại sao khi nhúng symbol table vào chính file ELF kernel mà địa chỉ các hàm không bị dịch chuyển sai lệch (drift)?**  
   **Đáp:** Vì trong `kernel/kernel.ld`, section `.ksym` được đặt ở **cuối cùng** (sau `.text`, `.rodata`, `.data`, `.bss`). Pass 1 dùng `ksymtab_stub.o` để định vị toàn bộ code trong `.text`; Pass 2 thay bằng `ksymtab.o` chỉ mở rộng vùng `.ksym` phía sau nên địa chỉ mọi hàm phía trên giữ nguyên 100%. Sau link, `Makefile` chạy `gen_ksym.py --verify` và `verify_ksym.py` để khẳng định 0 drift.

2. **Hỏi: Tại sao trong `backtrace()`, khi tra cứu tên hàm lại truyền `return_address - 1` thay vì `return_address` hay `return_address - 4`?**  
   **Đáp:** Thanh ghi `ra` trỏ tới lệnh *ngay sau* lệnh gọi hàm (nếu lệnh gọi ở cuối hàm, `ra` có thể trùng địa chỉ đầu của hàm kế tiếp hoặc ngoài vùng hàm). Kiến trúc `rv64gc` có cả lệnh chuẩn 4 byte (`jal`/`jalr`) và lệnh nén 2 byte (`c.jalr`). Nếu trừ 4 có thể lùi quá sang lệnh trước đó đối với lệnh 2 byte; trừ 1 byte luôn rơi chắc chắn vào bên trong lệnh gọi.

3. **Hỏi: `backtrace()` có chạy an toàn khi stack bị hỏng hoặc gọi từ `panic()` sớm lúc boot không?**  
   **Đáp:** Có giới hạn an toàn: hàm kiểm tra `fp` phải nằm trong phạm vi 1 trang stack hiện tại `[stack_bottom + 16, stack_top)`, căn chỉnh 8 byte, và mỗi bước đi lên phải thỏa mãn `previous_fp > fp`. Nếu vi phạm hoặc `ra == 0`, vòng lặp dừng ngay để tránh double panic. Giới hạn: backtrace chỉ đi trong 1 trang kernel stack hiện tại, không đi xuyên qua `trapframe` về user stack và không giải mã các hàm đã bị compiler inline/tail-call.

4. **Hỏi: Trong `kprof`, tại sao không tra cứu tên hàm (`ksym_lookup`) ngay trong hàm `kprof_sample()` ở ngắt timer cho tiện?**  
   **Đáp:** Đường ngắt timer chạy khi interrupts tắt; ta giữ đường này $O(1)$, không lock, không cấp phát, không `printk`, không binary search để giảm tối đa nhiễu và tránh nguy cơ deadlock. Việc symbolization chỉ thực hiện theo yêu cầu ở user space khi chạy `kprof top/fn/dump` thông qua `KPROF_CMD_SYM`.

5. **Hỏi: Làm sao `kprof` đảm bảo không đọc nhầm dữ liệu đang ghi dở khi chạy đa nhân (4 CPU)?**  
   **Đáp:** Mỗi CPU ghi riêng vào buffer `kcpu[cpuid()]`, publish `count` bằng `__ATOMIC_RELEASE` và reader đọc bằng `__ATOMIC_ACQUIRE` nên không bao giờ thấy entry ghi dở. Khi gọi `kprof stop`, kernel đặt `kprof_running = 0` với `__ATOMIC_SEQ_CST` và spin-wait đến khi cờ `busy` của cả `NCPU` về 0 (quiescent stop), rồi mới cho phép `RESET`. Control path dùng `sleeplock kprof_ctl` nên an toàn khi `copyout()` ra user.

6. **Hỏi: Tại sao `kprof` tuyệt đối không dùng bảng symbol kernel để giải mã các mẫu `user` PC?**  
   **Đáp:** User process và kernel chạy ở hai không gian địa chỉ khác nhau (`user PC < KERNBASE`, kernel ở `>= KERNBASE`). Nếu tra bừa địa chỉ user hoặc tra khi chưa tách cờ `is_user`, sẽ gán sai tên hàm hoặc nhầm lẫn không gian địa chỉ. Trong thiết kế hiện tại, kernel PC được giải mã qua `ksym_lookup`, còn user PC chỉ gắn `pid` và in `<user>`.

7. **Hỏi: Trong `lockstat`, tại sao không cộng trực tiếp `failed_attempts` vào biến đếm ngay trong vòng `while (__sync_lock_test_and_set(...))`?**  
   **Đáp:** Nếu nhiều CPU cùng ghi trực tiếp vào `lk->failed_attempts` trong lúc tranh chấp, vừa bị race condition (mất số đếm nếu không dùng atomic fetch-add), vừa gây cache-line bouncing liên tục làm phình overhead. Thay vào đó, mỗi CPU chỉ tăng biến cục bộ `spins` trên thanh ghi; chỉ sau khi đã chiếm được lock (single writer) mới cập nhật counter của `lk`.

8. **Hỏi: Cơ chế đồng bộ nào giúp `lockstat` đọc snapshot đa nhân không bị rách dữ liệu (torn read) mà vẫn không khóa spinlock đích?**  
   **Đáp:** Dùng **seqlock** (`stat_seq` trên `struct spinlock`): writer tăng `stat_seq` lên số lẻ trước khi sửa 3 counter và tăng lên số chẵn sau khi xong; reader kiểm tra `s1 == s2` và đều là số chẵn. Ngoài ra, để bảo vệ danh sách `lock_registry`, module dùng khóa thô `reg_lock` nội bộ không tự instrument để tránh đệ quy vô tận.

9. **Hỏi: Tại sao `lockstat reset` dùng cơ chế baseline-delta (`base_*`) thay vì gán thẳng `acquisitions = 0`?**  
   **Đáp:** Gán thẳng `= 0` từ CPU gọi `reset` sẽ xung đột ghi đồng thời (data race) với CPU khác đang giữ lock và cập nhật `acquisitions`. Dùng `base_*` dưới `reg_lock` và trả về `raw - base` giúp giữ bất biến single-writer cho các counter thô.

10. **Hỏi: Với kết quả benchmark `kprof` trên `io 20` bị lệch +52.9% / +66.7%, nhóm giải thích thế nào?**  
    **Đáp:** `kbench io 20` chỉ mất `2.4–5.2` ticks; vì đồng hồ `uptime()` của xv6 có độ phân giải thô **100 ms/tick**, sai lệch chỉ 1–2 ticks đã tạo biến động lớn theo tỷ lệ phần trăm, cộng thêm ở bản tích hợp có bật sẵn `lockstat` trên các lock I/O (`bcache`, `log`, `virtio_disk`). Thực tế so sánh `prof-on` vs `prof-off` trên cùng binary thì `prof-on` (`3.8` / `4.6` ticks) không chậm hơn `prof-off` (`4.0` / `5.2` ticks).
