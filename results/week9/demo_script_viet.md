# Kịch bản Thuyết trình & Demo Trực tiếp — Phần `lockstat` (Việt)

- **Người trình bày:** Nguyễn Tuấn Việt (`viet241129`, MSSV: `20233713`)
- **Tổng thời lượng mục tiêu:** **~6 phút 30 giây** (nằm trong phiên trình bày + Q&A **20 phút** của cả nhóm; Sơn ~6–7 phút, Tú ~6–7 phút, Việt ~6–7 phút kèm phần dự phòng cho Q&A)
- **4 trọng tâm trình bày:** (1) Công cụ `lockstat` & trạng thái registry; (2) Phát hiện và xếp hạng `contention`; (3) Bộ kiểm thử tự động `LS01`–`LS08` & expected-panic; (4) Stress test chống rò rỉ slot (`leak=0`) & tóm tắt overhead.

---

## 0. Checklist chuẩn bị trước giờ Demo (30 giây trước khi lên bảng)

Chạy kiểm tra nhanh ở thư mục repository để bảo đảm môi trường sạch, không có tiến trình QEMU chạy ngầm và `fs.img` đã sẵn sàng (tránh tốn thời gian biên dịch khi đang trình bày):

```bash
cd /home/nguyentuanviet20233713/xv6-riscv
pgrep -a qemu || echo "OK: No lingering QEMU"
sha256sum -c results/week8/SHA256SUMS
```

> **Lưu ý bảo toàn log đóng băng:** Khi chạy demo/suite trực tiếp lúc luyện tập hoặc trình bày, truyền thêm `--log results/week9/demo_live.log` (hoặc `LOG_FILE=results/week9/suite_live.log`) để không ghi đè các tệp log Tuần 8 đã khóa checksum trong `results/week8/SHA256SUMS`.

---

## 1. Phân bổ nhịp nói & Thao tác trực tiếp (~6 phút 30 giây)

| Nhịp | Thời gian | Trọng tâm | Lệnh gõ trực tiếp | Điểm nhấn trên màn hình |
|---|---|---|---|---|
| **Nhịp 1** | 0:00 – 1:00 (60s) | **`lockstat` & Kiến trúc Registry** | `./test_runner.sh --cpus 4 --demo --log results/week9/demo_live.log` | `Step 1`: `active=156 capacity=192 dropped=0 enabled=1`, `counters reset to 0` |
| **Nhịp 2** | 1:00 – 3:00 (120s) | **Contention đa nhân (`locktest` + `usertests` + `delta`)** | *(quan sát `Step 2`, `Step 3`, `Step 4` đang chạy; đối chiếu log `results/week8/usertests_lockstat.log`)* | `Step 2`: so `--sort=acquires` vs mặc định; `Step 3`: `usertests` làm lộ `virtio_disk`, `proc`, `wait_lock`; `Step 4`: `pipe` vọt lên đầu |
| **Nhịp 3** | 3:00 – 4:45 (105s) | **Bộ test `LS01`–`LS08`, `--raw` & Expected-Panic** | *(quan sát `Step 5`: `LS06`, `LS08`)* rồi chạy `CPUS=4 LOG_FILE=results/week9/suite_live.log ./test_runner.sh` | `LS06: 0 corruptions`, `LS08: dropped=0->6, leak=0`, suite `18/18 PASS` |
| **Nhịp 4** | 4:45 – 6:30 (105s) | **Stress, Leak Check, Hồi quy & Overhead** | Chạy nhanh 1 boot 3 chu kỳ trong `make qemu CPUS=4` -> `locktest longstress 3` và mở log Tuần 8 & Tuần 7 | `[CYCLE 1..3/3] reg_active=156/192 ... leak=0 OK`; `usertests_full.log`; `overhead_report.md` |

---

## 2. Kịch bản chi tiết từng nhịp

### Nhịp 1 (0:00 – 1:00): Giới thiệu `lockstat` và trạng thái Registry
1. **Lệnh gõ:**
   ```bash
   ./test_runner.sh --cpus 4 --demo --log results/week9/demo_live.log
   ```
   *(Lệnh này chạy khép kín 5 bước trong ~42 giây trên kernel đã build. Trong khi QEMU boot và chạy các bước, giữ màn hình terminal hiển thị rõ output.)*

2. **Kết quả chỉ cho giảng viên trên màn hình (`[DEMO STEP 1/5]`):**
   ```text
   lockstat info
   lockstat registry: active=156 capacity=192 dropped=0 enabled=1
   $ lockstat reset
   lockstat: counters reset to 0
   ```

3. **Lời dẫn ngắn gọn:**
   - *"Em phụ trách module thống kê khóa xoay `lockstat`, hệ thống test runner một lệnh, stress và CI cho nhóm. Để đo contention thực của spinlock đa nhân — vốn tắt ngắt nên sampling profiler khó quan sát hết — mỗi `struct spinlock` gắn bộ đếm tại chỗ và đăng ký vào `lock_registry` 192 slot."*
   - *"Ở Bước 1, khi xv6 vừa boot xong và mở shell, `lockstat info` báo `active=156/192` — gồm đúng 155 spinlock tĩnh của kernel như `kmem`, `proc[0..63]`, `bcache`, `itable`, `sleep lock` cộng pipe shell — chưa tràn (`dropped=0`), đang bật (`enabled=1`). Sau đó `lockstat reset` đặt mốc baseline `base_*` về 0 logic mà không ghi đè trực tiếp counter của các CPU đang chạy."*

---

### Nhịp 2 (1:00 – 3:00): Minh họa Contention đa nhân trên `locktest`, `usertests` và `lockstat delta`
1. **Kết quả chỉ cho giảng viên trên màn hình (`[DEMO STEP 2/5]`, `[DEMO STEP 3/5]` và `[DEMO STEP 4/5]`):**
   - Ở `Step 2` (`locktest contention --cpus=4`):
     - Bảng `lockstat --sort=acquires`: đứng đầu là các khóa có tần suất gọi cao (`proc`, `sleep lock`, `kmem`).
     - Bảng `lockstat` (mặc định `--sort=contended`, tie-break `FAILED_SPINS`): các khóa có `CONTENDED` và `FAILED_SPINS` cao nổi lên đầu.
   - Ở `Step 3` (bước bắt buộc chứng minh contention trên `usertests`: `lockstat reset` → `usertests pipe1; usertests forkfork; usertests sharedfd` → `lockstat --sort=acquires` → `lockstat`):
     ```text
     ID      LOCK NAME         ACQUIRES      CONTENDED     FAILED_SPINS
     --------------------------------------------------------------------
     155     virtio_disk       10143         1420          4625300
     14      proc              60580         388           10849333
     15      proc              60381         382           10407260
     6       wait_lock         1647          327           1574683
     ...
     ```
     *(Giải thích thêm kết quả đầy đủ hơn khi chạy trọn `usertests -q` trên `CPUS=4` trong `results/week8/usertests_lockstat.log`: `virtio_disk` đạt `6,599` contended / `21,192,108` failed spins, `proc` đến `1,445` contended, `wait_lock` `1,081` contended, `log` `97` contended, `kmem` `30` contended.)*
   - Ở `Step 4` (`locktest pulse 12 30 &; lockstat delta 1`):
     ```text
     === LOCKSTAT DELTA (10 ticks) ===
     ID      LOCK NAME         ACQUIRES      CONTENDED     FAILED_SPINS
     --------------------------------------------------------------------
     235     pipe              7760          3535          7088920
     10      proc              44142         298           8787
     ...
     ```
     *(Lưu ý: số `ID` và số đếm cụ thể có thể dao động nhẹ giữa mỗi lần chạy do lập lịch 4 hart trên QEMU TCG, nhưng khóa `"pipe"` luôn đứng đầu bảng `CONTENDED` và `FAILED_SPINS`.)*

2. **Lời dẫn ngắn gọn:**
   - *"Ở Bước 2, với cùng workload 4 CPU, cờ `--sort=acquires` chỉ ra lock gọi nhiều nhất, còn `lockstat` mặc định xếp theo `CONTENDED` và `FAILED_SPINS`."*
   - *"Ở Bước 3, theo đúng yêu cầu của đề tài, em reset bộ đếm và chạy trực tiếp các bài kiểm thử chuẩn của `usertests` (`pipe1`, `forkfork`, `sharedfd`): bảng xếp hạng cho thấy rõ `virtio_disk`, `proc` và `wait_lock` là những điểm nghẽn tranh chấp lớn nhất khi các tiến trình fork và truy xuất I/O đồng thời (bản chạy trọn `usertests -q` cũng đã lưu tại `results/week8/usertests_lockstat.log`)."*
   - *"Ở Bước 4, `lockstat delta 1` đo cửa sổ 1 giây trong lúc `locktest pulse` chạy ngầm mà không làm thay đổi baseline toàn cục: `pipe` nổi lên đầu với hàng triệu `FAILED_SPINS`, còn các khóa `"proc"` trùng tên vẫn tách biệt hoàn toàn nhờ `id` duy nhất."*

3. **Thao tác phụ trực tiếp (nếu hội đồng yêu cầu xem `--raw` hoặc phím `Ctrl-L`):**
   Mở `make qemu CPUS=4`, gõ `lockstat --raw --sort=acquires` để minh họa định dạng TAB-delimited ổn định cho script, và nhấn `Ctrl-L` để minh họa `printalllockstat()` ở console interrupt, sau đó thoát bằng `Ctrl-A X`.

---

### Nhịp 3 (3:00 – 4:45): Bộ kiểm thử tự động `LS01`–`LS08`, `--raw` và Expected-Panic
1. **Kết quả chỉ ngay ở cuối `--demo` (`[DEMO STEP 5/5]`):**
   ```text
   [PASS] LS06: 150 concurrent snapshots verified with 0 corruptions
   $ locktest ls08
   [PASS] LS08: Overflow safe (cap=192, dropped=0->6) and slot reused (id=5341)
   ...
   [SUMMARY] Demo tu dong (CPUS=4): 5/5 STEPS PASS
   ```
   *(Chỉ ra hai điểm cốt lõi: `LS06` xác nhận seqlock `stat_seq` giúp reader đọc song song với 3 writer đa nhân mà `0` lần torn read; `LS08` lấp đầy 192/192 slot ghi nhận `dropped` tăng mà kernel vẫn tạo pipe bình thường, đóng lại trả về `leak=0` và tái sử dụng được slot.)*

2. **Lệnh gõ tiếp theo (chạy trọn bộ suite 18 case trên `CPUS=4` trong ~20 giây):**
   ```bash
   CPUS=4 LOG_FILE=results/week9/suite_live.log ./test_runner.sh
   ```

3. **Kết quả chỉ cho giảng viên trên màn hình:**
   - `BOUNDARY`: kiểm tra tham số sai (`ctl(999)`, `buf=NULL`, `max=-1/0`, runtime toggle).
   - `LS01`–`LS08`: toàn bộ 8 oracle chức năng và đồng bộ đều `PASS`.
   - `CLI x 7` (`lockstat`, `--sort=acquires`, `--raw`, `--raw --sort=acquires`, `info`, `reset`, `delta 1`): `PASS`, trong đó 2 case `--raw` kiểm tra định dạng TAB-delimited và thứ tự sort thật.
   - `Expected-Panic Reboot Check`: bắt đúng `panic: init exiting` và hủy QEMU an toàn không kẹt runner.
   - `[SKIP] IN01`: giải thích rõ `test_runner.py` đã có hook `detect_kprof()` kèm hậu kiểm `; echo IN01_DONE`, hiện `SKIP` vì nhánh `feature/lockstat` chạy độc lập trước khi hợp nhất `kprof` vào `main`.
   - Tổng kết: `[SUMMARY] Ket qua kiem thu (CPUS=4): 18/18 PASS`.

4. **Lời dẫn ngắn gọn:**
   - *"Toàn bộ suite chạy bằng một lệnh duy nhất `./test_runner.sh`, kiểm tra từ oracle đếm chính xác `LS01`–`LS02`, ép contention đa nhân `LS03`, invariant `LS04`, tách ID trùng tên `LS05`, seqlock `LS06`, reset đồng thời `LS07`, tràn registry `LS08`, xuất `--raw` ổn định đến expected-panic — đạt 18/18 PASS trên cả `CPUS=4` lẫn `CPUS=1`."*

---

### Nhịp 4 (4:45 – 6:30): Stress Test đa chu kỳ (`leak=0`), Hồi quy & Overhead
1. **Lệnh gõ (trình diễn trực tiếp 1 boot 3 chu kỳ ~13 giây trong QEMU, không chờ đủ 10 boot ~2.2 phút trên bục):**
   ```bash
   (sleep 1; printf "locktest longstress 3\n") | timeout 25s make qemu CPUS=4 || true
   ```
   *(Hoặc gõ trực tiếp trong `make qemu CPUS=4` rồi thoát bằng `Ctrl-A X`. Để an toàn hơn về timing pipe, có thể dùng trực tiếp log đã chạy hoặc chạy `python3 -c` nhỏ; nếu thích sạch và chắc chắn 100%, chạy luôn `make qemu CPUS=4` rồi gõ `locktest longstress 3`, sau khi thấy `LONG_STRESS_TEST: [PASS]` nhấn `Ctrl-A X`.)*

   Lệnh xem nhanh kết quả 30 chu kỳ đầy đủ, hồi quy & benchmark đã lưu:
   ```bash
   tail -n 18 results/week8/long_stress_cpus4.log
   tail -n 18 results/week8/long_stress_cpus1.log
   tail -n 10 results/week8/usertests_full.log results/week8/crash.log
   ```

2. **Kết quả chỉ cho giảng viên trên màn hình:**
   - Trong `locktest longstress 3`: từng chu kỳ `[CYCLE 1/3]` đến `[CYCLE 3/3]` phối hợp `fork/exit` + `pipe` + `sbrk` + file I/O + đọc snapshot + reset xen kẽ, luôn kết thúc `reg_active=156/192 dropped=0 ... leak=0 OK`.
   - Trên log đóng gói Tuần 8 (`results/week8/long_stress_cpus4.log` và `long_stress_cpus1.log`): `10/10 boots PASS, 30/30 cycles PASS, registry slot leaks=0` cho cả `CPUS=4` và `CPUS=1`.
   - Full `usertests` (`results/week8/usertests_full.log`) và `usertests -q` (`results/week8/usertests.log`): `ALL TESTS PASSED`; `crash`: `3/3 OK` (`log`, `forphan`, `dorphan`).
   - Nhắc nhanh số liệu Overhead (`results/week7/overhead_report.md`, đo tại Tuần 7 trên commit `92c7c9e`, 7 lần xen kẽ): trên cùng binary `LOCKSTAT=1`, chi phí bật `lockstat` so với `CTL_DISABLE` là `+2.96%` (Light `CPUS=1`), `+4.46%` (Light `CPUS=4`) và `+4.76%` (Contended `CPUS=4` với ~2.84 triệu lượt acquire); luồng đọc định kỳ ~168 snapshot chỉ dao động trong biên nhiễu chuẩn của QEMU TCG.

3. **Lời dẫn kết thúc phần Việt:**
   - *"Qua 60 chu kỳ long-stress trên `CPUS=1` và `CPUS=4`, không có bất kỳ slot nào bị rò rỉ hay sai invariant nhờ `unregister_lock()` chạy trước `kfree()` dưới `reg_lock`. Em xin chuyển phần trình bày tiếp theo cho bạn [Tú/Sơn] hoặc sẵn sàng trả lời Q&A từ hội đồng."*

---

## 3. Phương án Dự phòng khi Máy / QEMU Trục trặc (Fallback Plan)

| Sự cố có thể gặp | Xử lý tại chỗ ngay lập tức | Minh chứng đóng gói sẵn thay thế |
|---|---|---|
| **QEMU treo / kẹt tiến trình cũ** | Nhấn `Ctrl-C` hoặc chạy `pkill -9 -f qemu-system-riscv64` | Chuyển ngay sang đọc raw logs đã lưu kèm checksum SHA256 |
| **QEMU TCG chạy quá chậm / Timeout** | Tăng `--stress-timeout` hoặc dừng thao tác live và trình bày log Tuần 8 | Các file log Tuần 8 đã chạy trên trạng thái mã đóng băng (xác thực qua `SHA256SUMS`) |
| **`test_runner.sh` hoặc Python lỗi môi trường** | Chạy trực tiếp `make qemu CPUS=4` và gõ tay 3 lệnh `lockstat info`, `locktest contention --cpus=4`, `lockstat` | Đối chiếu kết quả toàn suite từ `results/week8/` |

### Bộ lệnh mở nhanh log dự phòng (đã xác minh SHA256 trong `results/week8/SHA256SUMS`)
```bash
# 1. Xem toàn bộ output Demo 5 bước (CPUS=4) và usertests -q + lockstat
cat results/week8/demo_output.log
tail -n 45 results/week8/usertests_lockstat.log

# 2. Xem kết quả Full Suite 18/18 PASS trên CPUS=4 và CPUS=1
cat results/week8/suite_cpus4.log
cat results/week8/suite_cpus1.log

# 3. Xem kết quả Long-Stress 30 chu kỳ (leak=0) trên CPUS=4 và CPUS=1
tail -n 20 results/week8/long_stress_cpus4.log results/week8/long_stress_cpus1.log

# 4. Xem kết quả hồi quy xv6 gốc & bảng Overhead Tuần 7
tail -n 10 results/week8/usertests_full.log results/week8/usertests.log results/week8/crash.log
sed -n '20,38p' results/week7/overhead_report.md

# 5. Chứng minh tính xác thực của các log trên bằng checksum (0 WARNING)
sha256sum -c results/week8/SHA256SUMS
```
