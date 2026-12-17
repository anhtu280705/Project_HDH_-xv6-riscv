# GHI CHÉP TỔNG QUAN & KIẾN THỨC NỀN TẢNG — BTL HỆ ĐIỀU HÀNH (ĐỀ TÀI 3: 26103)

**Đề tài:** `Kernel Debugging and Observability Toolkit on xv6-riscv`  
**Nhóm thực hiện:** Nguyễn Anh Tú (`20233691`), Trần Thái Sơn (`20233625`), Nguyễn Tuấn Việt (`20233713`)  
**Mục đích tài liệu:** Tổng hợp kiến thức từ gốc rễ (base), giải thích rõ các thuật ngữ trong mã nguồn để ôn tập và bổ sung dần trước khi thuyết trình.

---

## 1. Bức tranh gốc (Base): Hệ điều hành xv6 chạy như thế nào?

Trong `xv6-riscv` luôn có **2 khu vực tách biệt**:

- **User space (Không gian người dùng):** Nơi chạy các lệnh bạn gõ trong shell như `ls`, `cat`, `kprof`, `lockstat`, `bttest`. Code ở đây **không được tự ý chạm vào phần cứng hay bộ nhớ của nhân**.
- **Kernel space (Không gian nhân):** "Bộ não" nằm trong thư mục `kernel/` — trực tiếp điều khiển CPU, RAM, ổ đĩa, và chia lượt chạy cho các chương trình.

Muốn từ User space gọi vào Kernel space để nhờ làm việc (ví dụ: đọc file, bật profiler, lấy số liệu khóa), chương trình phải đi qua một "cổng kiểm soát" gọi là **System Call (`syscall`)**. Nhóm đã mở thêm **5 cổng mới** (`23` đến `27`).

---

## 2. Từ điển các thuật ngữ nền tảng trong code nhóm

- **`PC` (Program Counter):** Giống như **ngón tay chỉ dòng** của CPU — tại mỗi thời điểm, `PC` cho biết CPU đang chạy đúng lệnh ở địa chỉ bộ nhớ nào.
- **Ngắt (`Interrupt` / `Trap`) và file `kernel/trap.c`:**
  - Khi CPU đang chạy bình thường mà có sự kiện chen ngang (ví dụ: **đồng hồ hẹn giờ reo**, ổ đĩa đọc xong, hoặc chương trình gọi `syscall`), CPU sẽ tạm dừng việc đang làm và nhảy vào `kernel/trap.c` để xử lý.
  - Vì CPU có thể đang ở 1 trong 2 khu vực lúc bị chen ngang, nên `trap.c` chia làm **2 hàm**:
    - **`usertrap()`**: Bị chen ngang khi CPU **đang chạy code User** (ví dụ đang chạy chương trình `kbench`). Địa chỉ lệnh bị dừng được CPU cất vào `p->trapframe->epc`.
    - **`kerneltrap()`**: Bị chen ngang khi CPU **đang chạy code Kernel** (ví dụ đang chạy trong nhân). Địa chỉ lệnh bị dừng được CPU lưu trong thanh ghi `sepc`.
- **Ngắt đồng hồ (`Timer Interrupt`, trong code là `which_dev == 2`):** Cứ đều đặn khoảng **100 ms (1 tick)**, đồng hồ phần cứng lại "gõ cửa" CPU một lần để hệ điều hành đổi lượt cho chương trình khác chạy.
- **Ngăn xếp (`Stack`) & `Frame Pointer (s0)`:** Khi hàm A gọi hàm B rồi B gọi C, CPU xếp chồng thông tin từng hàm lên một vùng nhớ gọi là **Stack**. Thanh ghi **`s0`** giữ địa chỉ đánh dấu đầu mỗi tầng (frame), nhờ đó có thể lần ngược từ C → B → A.
- **File `ELF` & Bảng `Symbol Table (.ksym)`:** Khi biên dịch xong, nhân xv6 là một file thực thi chuẩn **ELF** (`kernel/kernel`). Bên trong CPU chỉ hiểu địa chỉ số (như `0x8000184c`), còn **Symbol Table** là "từ điển" dịch địa chỉ số đó sang **tên hàm tiếng Anh** (như `kprof_spin+0x12`).
- **`Spinlock` (`kernel/spinlock.c`):** Khi có 4 CPU chạy cùng lúc và muốn cùng sửa một bảng dữ liệu trong kernel, chúng phải xin một cái "chìa khóa" gọi là **spinlock** (`acquire()`). CPU nào đến sau thấy khóa đang bị giữ thì đứng **quay vòng tại chỗ (spin)** chờ đến khi CPU kia trả khóa (`release()`). Trong lúc giữ spinlock, CPU phải **tắt ngắt (`push_off()`)** để tránh tự kẹt chết (deadlock).
- **`Per-CPU` & `Lock-free`:** Thay vì để 4 CPU dùng chung 1 mảng dữ liệu (sẽ phải dùng spinlock gây chậm), ta cấp **mỗi CPU 1 mảng riêng (`per-CPU`)**. CPU nào tự ghi vào mảng của CPU đó → không cần khóa (**lock-free**).

---

## 3. Bài toán lớn & Nhóm đã làm gì, làm như thế nào?

**Bài toán lớn:** Nhân xv6 gốc không có công cụ quan sát bên trong — khi lỗi không biết lỗi ở hàm nào, khi chậm không biết CPU đang kẹt ở đâu hay đang đứng chờ khóa nào. Nhóm xây dựng 3 công cụ để giải quyết đúng 3 vấn đề đó:

| Thành viên | Bài toán cụ thể | Đã làm như thế nào? (Ghép các khái niệm trên) |
|---|---|---|
| **Sơn**<br>*(Backtrace & `.ksym`)* | Khi kernel sập (`panic()`), chỉ hiện 1 dòng chữ, không biết chuỗi hàm nào gọi tới lỗi. | 1. Viết `backtrace()` (`kernel/backtrace.c`) lần ngược theo thanh ghi `s0` trên stack để lấy danh sách địa chỉ quay về.<br>2. Nhúng "từ điển" tên hàm `.ksym` vào cuối file `kernel/kernel` lúc biên dịch 2 bước (`tools/gen_ksym.py`) để tự dịch địa chỉ sang tên hàm ngay lúc `panic()`, không cần đọc đĩa. |
| **Tú**<br>*(Sampling Profiler `kprof`)* | Máy chạy chậm, muốn biết CPU đang tốn thời gian ở hàm nào nhất. | 1. Cắm 1 dòng code `kprof_sample()` vào đúng chỗ **Timer Interrupt (`which_dev == 2`)** trong cả `usertrap()` (lấy `epc`) và `kerneltrap()` (lấy `sepc`) của `kernel/trap.c`.<br>2. Mỗi khi đồng hồ reo, CPU tự ghi nhanh `PC` + `PID` + `user/kernel` vào mảng **per-CPU riêng (`lock-free`)** trong `kernel/kprof.c`.<br>3. Khi gõ `kprof top` hoặc `kprof fn` ở User space, công cụ đọc mảng mẫu ra, đếm xem `PC` nào xuất hiện nhiều nhất, rồi nhờ "từ điển" của Sơn dịch tên hàm (chỉ dịch cho kernel PC, còn user PC giữ nguyên là `<user>`). |
| **Việt**<br>*(Lock Statistics `lockstat`)* | 4 CPU tranh nhau spinlock làm chậm máy, nhưng `kprof` không thấy được vì giữ spinlock bị tắt ngắt. | 1. Sửa `acquire()` trong `kernel/spinlock.c`: trong lúc CPU quay vòng chờ khóa thì đếm số vòng thất bại (`failed_attempts`); khi lấy được khóa thì cộng vào `acquisitions` và `contended_acquisitions`.<br>2. Lưu danh sách các khóa vào một bảng (`lock_registry`), dùng cơ chế số thứ tự chẵn/lẻ (**seqlock**) để lệnh `lockstat` ở User space đọc được bảng thống kê an toàn mà không phải khóa hệ thống. |

---

## 4. Ba câu hỏi tự kiểm tra độ hiểu bài

1. **Tại sao `kprof` phải móc vào cả `usertrap()` lẫn `kerneltrap()` trong `trap.c`?**  
   *Trả lời:* Vì khi đồng hồ reo, CPU có thể đang chạy code User hoặc đang chạy code Kernel — móc cả hai mới bắt được điểm nóng ở cả hai nơi.
2. **Tại sao phần của Tú dùng mảng `per-CPU` mà không dùng chung 1 mảng có spinlock?**  
   *Trả lời:* Vì code chạy ngay trong ngắt timer; dùng mảng riêng cho từng CPU thì không cần lock, không gây kẹt hay làm chậm hệ thống.
3. **Tại sao đã có `kprof` của Tú rồi vẫn cần thêm `lockstat` của Việt?**  
   *Trả lời:* Vì khi CPU đứng chờ spinlock trong `acquire()`, ngắt timer bị tắt bởi `push_off()`, nên `kprof` không chụp mẫu được ở đoạn đó — cần `lockstat` đếm trực tiếp trong `spinlock.c`.

---

## 5. Chi tiết phần của Tú (Sampling Profiler `kprof`): 5 câu chuyện & 3 sơ đồ cơ chế

### 5.1. Tóm tắt 5 vấn đề thực tế và cách giải quyết

1. **Làm sao biết máy tốn thời gian ở đâu mà không làm chậm máy?**
   - *Vấn đề:* CPU chạy hàng triệu lệnh/giây, nếu đếm từng lệnh thì máy sẽ đứng hình.
   - *Giải pháp:* Tận dụng **chuông đồng hồ phần cứng (Timer Interrupt)** cứ ~100 ms reo 1 lần để "chụp ảnh nhanh" xem CPU đang ở lệnh nào (`kprof_sample()` gắn ở cả `usertrap()` và `kerneltrap()` trong `kernel/trap.c`).

2. **4 CPU cùng chụp ảnh một lúc thì ghi vào đâu để không đánh nhau?**
   - *Vấn đề:* Nếu 4 CPU cùng ghi vào chung 1 mảng sẽ phải dùng khóa (gây chậm hoặc deadlock trong ngắt) hoặc bị ghi đè làm hỏng dữ liệu.
   - *Giải pháp:* Phát cho **mỗi CPU 1 quyển sổ riêng** (`kcpu[0..NCPU-1]`, mỗi sổ tối đa 256 mẫu, căn chỉnh 64B). Hết 256 dòng thì dừng ghi và tăng `dropped++` thay vì ghi tràn.

3. **Đang có CPU viết dở vào sổ mà người dùng bấm `STOP` rồi `RESET` thì sao?**
   - *Vấn đề:* Nếu CPU B xóa sạch bộ đệm đúng lúc CPU A đang ghi dở 1 mẫu thì dữ liệu bị rách và sai tổng số.
   - *Giải pháp:* Dùng cơ chế **Dừng tĩnh đa nhân (`Quiescent Stop`)** với biển báo `busy` của từng CPU và `sleeplock kprof_ctl`. Nếu đang chạy mà cố `RESET` sẽ trả lỗi `-1`.

4. **Trong sổ chỉ ghi địa chỉ số (`0x8000184c`), làm sao hiện ra tên hàm mà không nhầm?**
   - *Vấn đề:* Tra từ điển tên hàm ngay trong ngắt sẽ làm chậm ngắt; hơn nữa bản đồ địa chỉ của `user` khác hoàn toàn bản đồ địa chỉ của `kernel`.
   - *Giải pháp:* Đẩy toàn bộ việc gom nhóm (Shell Sort) và dịch tên hàm ra ngoài ngắt khi người dùng chạy `kprof fn` / `kprof top`. Chỉ dịch tên hàm cho `kernel PC` (qua `ksym_lookup()` của Sơn), còn `user PC` luôn hiển thị `<user>` kèm `PID`.

5. **Kiểm thử thế nào để chứng minh code đúng, bền và nhẹ?**
   - *Giải pháp:* Kiểm chứng qua **3 tầng tự động**: 15 bài test chức năng (`kproftest`: **15/15 PASS**) → Stress test lặp 20 lượt đa nhân (`run_kprof_tests.py`: **300/300 PASS**) → Benchmark so sánh trực tiếp với xv6 gốc (`bench_kprof.py`: **90 lượt đo**).

---

### 5.2. Hình 1 — Bắt mẫu ngắt Timer & Bộ đệm Per-CPU không khóa

![Cơ chế 1 & 2: Bắt mẫu ngắt Timer và bộ đệm Per-CPU](diagrams/kprof_diagram_1_timer_percpu.png)

**Giải thích đọc hình theo chiều mũi tên (từ trên xuống dưới):**
1. **`CLINT Timer Interrupt (~100 ms)`:** Cứ mỗi 0.1 giây, đồng hồ phần cứng phát ngắt (`which_dev == 2`).
2. **Rẽ 2 nhánh `User Mode` / `Kernel Mode`:**
   - Nếu CPU đang chạy chương trình người dùng → nhảy vào `usertrap()` trong `kernel/trap.c`, lấy địa chỉ từ `p->trapframe->epc` (`is_user = 1`).
   - Nếu CPU đang chạy trong nhân → nhảy vào `kerneltrap()` trong `kernel/trap.c`, lấy địa chỉ từ biến `sepc` đã lưu đầu handler (`is_user = 0`).
   - Cả 2 nhánh đều chụp địa chỉ **ngay trước khi gọi `yield()`**, tránh việc chuyển ngữ cảnh làm thay đổi tiến trình hoặc thanh ghi CSR.
3. **Hội tụ vào `kprof_sample(pc, is_user)` → Chia ra 4 hộp `kcpu[0]..kcpu[3]`:**
   - Mỗi CPU ghi vào mảng riêng của chính nó (`kcpu[cpuid()]`, căn chỉnh 64 byte để tránh nhiễu cache-line) → **hoàn toàn lock-free, chạy $O(1)$**, không `malloc`, không `printk`, không tra symbol trong ngắt.
4. **Ô quyết định `Bộ đệm còn chỗ? (count < 256)`:**
   - **Còn chỗ (nhánh xanh):** Ghi đủ `{pc, pid, cpu, is_user}` vào `buf[count]` rồi mới tăng `count` bằng `__ATOMIC_RELEASE` (đảm bảo reader không bao giờ đọc phải dòng ghi dở).
   - **Đã đầy (nhánh đỏ):** Không ghi đè mảng mà chỉ tăng `dropped++`. Khi profiler dừng luôn thỏa mãn bất biến: `recorded + dropped == kernel + user`.

---

### 5.3. Hình 2 — Dừng tĩnh đa nhân (`Quiescent Stop`) & Dịch tên hàm Kernel/User

![Cơ chế 3 & 4: Dừng tĩnh đa nhân và dịch tên hàm Kernel/User](diagrams/kprof_diagram_2_quiescent_and_sym.png)

**Giải thích đọc hình:**
- **Phần A — Cơ chế dừng tĩnh đa nhân (đọc song song 2 hàng):**
  - *Hàng trên (`CPU A` trong ngắt timer):* Bật cờ `busy = 1` (`SEQ_CST`) **trước** khi kiểm tra `kprof_running`; nếu đang bật thì ghi mẫu vào `kcpu[A]`; xong xuôi mới hạ `busy = 0` (`RELEASE`).
  - *Hàng dưới (`CPU B` khi gọi `kprof stop` → `reset`):* Giữ `sleeplock kprof_ctl`, tắt `kprof_running = 0` (`SEQ_CST`), rồi **đợi cho tới khi `busy == 0` trên mọi CPU** (mũi tên xanh nối giữa 2 hàng). Nhờ đó khi `stop` trả về, mọi CPU chắc chắn đã thoát khỏi `kprof_sample()`, đọc hoặc `RESET` hoàn toàn an toàn. (Nếu đang chạy mà gọi `RESET`, kernel từ chối trả `-1`.)
- **Phần B — Gom nhóm & Dịch tên hàm ngoài ngắt (đọc từ trái sang phải rồi rẽ nhánh):**
  - Khi gõ `kprof fn` / `kprof top` / `kprof dump`, tiện ích gọi `KPROF_CMD_READ` để chép dữ liệu ra user space (`copyout`), dùng **Shell Sort** sắp xếp, gom nhóm và tính `% = count / recorded`.
  - Tới bước phân loại `is_user`:
    - **Nhánh đỏ (`is_user == 1`, `User PC < KERNBASE`):** Tuyệt đối **không** tra bảng symbol kernel; chỉ in `<user>` kèm `PID`.
    - **Nhánh xanh (`is_user == 0`, `Kernel PC >= KERNBASE`):** Gọi `KPROF_CMD_SYM` nhờ hàm `ksym_lookup()` của Sơn tìm nhị phân $O(\log N)$ trên 211 symbol nhúng → trả về `ten_ham+0xoffset` (hoặc `<unknown>` nếu ngoài vùng hàm).

---

### 5.4. Hình 3 — Kiến trúc 3 tầng Kiểm thử & Đo lường Overhead

![Cơ chế 5: Kiến trúc 3 tầng kiểm thử và đo Overhead của kprof](diagrams/kprof_diagram_3_testing_pipeline.png)

**Giải thích đọc hình (từ tầng trên xuống tầng dưới):**
1. **Tầng 1 — 15 bài test chức năng tự động (`user/kproftest.c` — `15/15 PASS`):**
   - *Trạng thái (`KP01–KP05`):* Off có 0 mẫu, Start thu mẫu, Stop đóng băng, Reset khi đang chạy trả `-1`, gọi Start/Stop lặp nhiều lần không lỗi.
   - *Hot-Loop (`KP06 & KP06b`):* Tự chạy vòng lặp quay nóng trong kernel (`kprof_spin`) và user space, kiểm tra bắt trúng ≥ 70% mẫu (thực tế đạt 29–30/30 ticks).
   - *Phân loại & Sym (`KP07, KP11, KP12`):* Tách đúng User/Kernel PC, gán đúng `PID` tiến trình con, giải mã đúng symbol qua `KPROF_CMD_SYM`.
   - *Tràn & Lỗi (`KP09 & KP10`):* Hạ sức chứa bằng `SETCAP` để kiểm tra `dropped > 0` khi tràn; truyền con trỏ `NULL`/kernel/kích thước âm trả `-1` an toàn, không crash.
   - *Đa nhân & Leak (`KP08, KP13, KP14`):* Đọc snapshot trong lúc tiến trình khác lấy mẫu không hỏng dữ liệu; nhiều tiến trình gọi điều khiển đồng thời; lặp `fork`/`exit` không rò rỉ page nhớ hay file descriptor.
2. **Tầng 2 — Stress Test đa nhân (`scripts/run_kprof_tests.py` — `300/300 PASS`):**
   - Chạy lặp tự động `kproftest` **10 lượt trên `CPUS=1` + 10 lượt trên `CPUS=4`** (mỗi lượt boot QEMU mới tinh) → **20/20 lượt = 300/300 PASS**, log lưu tại `results/kprof/stress/summary.txt`.
3. **Tầng 3 — Đo lường Overhead (`scripts/bench_kprof.py` + `user/kbench.c`):**
   - Tự dựng bản `Stock xv6` (commit `7627784`), chạy xen kẽ `Stock` vs `Prof-Off` vs `Prof-On` lặp **5 lần/điểm** trên 3 workload (`cpu 500`, `sys 50`, `io 20`) ở `CPUS=1` và `CPUS=4` (tổng 90 lượt) → chứng minh `kprof` nằm trong biên sai số `±1 tick` của đồng hồ `100 ms/tick`, dữ liệu lưu tại `results/kprof/bench/summary.csv`.

---

## 6. Ghi chú mở (Bổ sung thêm sau khi tìm hiểu tiếp)

*(Mục này để trống sẵn — phần giải thích chi tiết về Module Backtrace của Sơn, Module Lockstat của Việt hoặc các cơ chế khác sẽ được tổng hợp tiếp vào đây khi bạn hỏi thêm.)*
