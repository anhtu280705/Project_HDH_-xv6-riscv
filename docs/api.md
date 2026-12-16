# Đặc tả API, ABI và Công cụ người dùng `lockstat`

Tài liệu này khóa hợp đồng giao diện giữa kernel và user-space của module `lockstat` ở giai đoạn Code Freeze (Tuần 8).

---

## 1. Kiểu dữ liệu và Hằng số dùng chung (`kernel/types.h`)

```c
#define LOCKSTAT_CTL_RESET   1
#define LOCKSTAT_CTL_CAP     2
#define LOCKSTAT_CTL_COUNT   3
#define LOCKSTAT_CTL_DROPPED 4
#define LOCKSTAT_CTL_ENABLE  5
#define LOCKSTAT_CTL_DISABLE 6
#define LOCKSTAT_CTL_STATUS  7

struct lockstat {
  uint id;
  char name[16];
  uint acquisitions;
  uint contended_acquisitions;
  uint failed_attempts;
};
```

- Kích thước `sizeof(struct lockstat)` = **32 bytes**.
- `id`: Định danh duy nhất khác `0` do kernel cấp khi `initlock()` lần đầu đăng ký. Hai lock cùng `name` (như `"pipe"` hoặc `"proc"`) luôn có `id` khác nhau.
- `name`: Chuỗi tên kết thúc bằng `'\0'` (tối đa 15 ký tự + NUL; nếu `lk->name == 0` xuất `"unnamed"`).
- `acquisitions`, `contended_acquisitions`, `failed_attempts`: Giá trị delta tính từ lần `LOCKSTAT_CTL_RESET` gần nhất (hoặc từ lúc boot nếu chưa reset). Chỉ các lock có `acquisitions > 0` mới được xuất trong snapshot.

---

## 2. Giao diện System Calls

Khai báo user-space (`user/user.h`) và số syscall (`kernel/syscall.h`):

| Syscall | Số | Prototype | Giá trị trả về |
|---|---:|---|---|
| `SYS_lockstat` | `27` | `int lockstat(struct lockstat *buf, int max);` | Số phần tử đã ghi vào `buf` (`0 <= n <= max`), hoặc `-1` nếu lỗi |
| `SYS_lockstat_ctl` | `25` | `int lockstat_ctl(int cmd);` | Kết quả theo từng lệnh `cmd`, hoặc `-1` nếu lỗi / không hợp lệ |

### 2.1. Quy tắc biên và lỗi của `sys_lockstat(buf, max)`
- `max < 0` → trả về `-1`.
- `max == 0` → trả về `0` (không đọc dữ liệu, không lỗi).
- `buf == 0` (NULL pointer) với `max > 0` → trả về `-1`.
- Tràn địa chỉ `dst + bytes < dst` hoặc `copyout()` vào vùng nhớ không hợp lệ / vượt `p->sz` → trả về `-1`.
- Nếu số lock có `acquisitions > 0` vượt quá `max`, chỉ ghi tối đa `max` phần tử vào `buf` và trả về `max`.

### 2.2. Hợp đồng lệnh của `sys_lockstat_ctl(cmd)`

| Lệnh `cmd` | Ý nghĩa | `LOCKSTAT=1` | `LOCKSTAT=0` (`LOCKSTAT_NO_INST`) |
|---|---|---|---|
| `LOCKSTAT_CTL_RESET` (1) | Đặt mốc baseline hiện tại về 0 logic | Trả `0` | Trả `0` |
| `LOCKSTAT_CTL_CAP` (2) | Dung lượng tối đa `lock_registry` | Trả `192` | Trả `0` |
| `LOCKSTAT_CTL_COUNT` (3) | Số slot đang đăng ký hiện tại | Trả `0..192` | Trả `0` |
| `LOCKSTAT_CTL_DROPPED` (4) | Tổng số lần không đăng ký được do đầy bảng | Trả `>= 0` | Trả `0` |
| `LOCKSTAT_CTL_ENABLE` (5) | Bật ghi nhận counters lúc runtime | Trả `0` | Trả `-1` |
| `LOCKSTAT_CTL_DISABLE` (6) | Tắt ghi nhận counters lúc runtime | Trả `0` | Trả `0` |
| `LOCKSTAT_CTL_STATUS` (7) | Trạng thái tracking (`1` = bật, `0` = tắt) | Trả `0` hoặc `1` | Trả `0` |
| Giá trị khác | Lệnh không hợp lệ | Trả `-1` | Trả `-1` |

### 2.3. State Contract cho Enable / Disable / Reset / Read
- **Gọi lặp `ENABLE` hoặc `DISABLE`:** Idempotent, trả về `0` (trừ khi build với `LOCKSTAT=0`, lệnh `ENABLE` trả `-1`).
- **`RESET` khi hệ thống đang bận nhiều CPU:** An toàn đồng thời dưới `reg_lock`; cập nhật `base_*` bằng giá trị đọc atomic tại thời điểm reset. Các lượt `acquire()` xảy ra đồng thời sẽ không tạo delta âm hay torn read (`LS07`).
- **Đọc snapshot khi tắt (`DISABLE`):** Vẫn đọc được các giá trị delta đã tích lũy trước lúc tắt cho đến khi gọi `RESET`.

---

## 3. Công cụ dòng lệnh `lockstat` (`user/lockstat.c`)

Buffer tĩnh hỗ trợ tối đa `MAX_LOCKS = 256` bản ghi (> `192` slot của kernel).

| Cú pháp | Hành vi & Output |
|---|---|
| `lockstat` / `lockstat --sort=contended` | In bảng cột `ID`, `LOCK NAME`, `ACQUIRES`, `CONTENDED`, `FAILED_SPINS`, sắp giảm dần theo `CONTENDED` (nếu bằng nhau sắp theo `FAILED_SPINS`) |
| `lockstat --sort=acquires` | In bảng sắp xếp giảm dần theo `ACQUIRES` |
| `lockstat --raw` | Xuất định dạng máy đọc ổn định phân tách bằng TAB (`\t`), không kẻ khung: dòng đầu `ID\tNAME\tACQUIRES\tCONTENDED\tFAILED_SPINS`, mỗi dòng tiếp theo `%u\t%s\t%u\t%u\t%u` (dùng TAB để bảo toàn tên lock có dấu cách như `"sleep lock"`). Kết hợp được với `--sort=acquires` hoặc `--sort=contended` ở mọi thứ tự cờ |
| `lockstat info` | In `lockstat registry: active=<n> capacity=<cap> dropped=<d> enabled=<0\|1>` |
| `lockstat reset` | Gọi `LOCKSTAT_CTL_RESET`, in `lockstat: counters reset to 0` |
| `lockstat enable` / `lockstat on` | Gọi `LOCKSTAT_CTL_ENABLE`, in `lockstat: tracking enabled` |
| `lockstat disable` / `lockstat off` | Gọi `LOCKSTAT_CTL_DISABLE`, in `lockstat: tracking disabled` |
| `lockstat delta [sec] [--raw]` | Chụp snapshot 1, `pause(ticks)` với `ticks = sec * 10` (mặc định `10` ticks ≈ 1 giây), chụp snapshot 2, tính delta theo `id` và in bảng `=== LOCKSTAT DELTA (<ticks> ticks) ===` (hoặc định dạng TAB nếu truyền `--raw`) |
| `lockstat -h` / `lockstat --help` | In hướng dẫn cú pháp ngắn và thoát mã `0` |

---

## 4. Các chế độ của chương trình kiểm thử `locktest` (`user/locktest.c`)

| Lệnh | Mô tả & Oracle kiểm chứng |
|---|---|
| `locktest` | Chạy tuần tự `boundary` + `LS01`–`LS08` |
| `locktest boundary` | Kiểm tra tham số sai (`ctl(999)`, `ctl(-1)`, `buf=0`, `max=-1`, `max=0`, toggle `ENABLE/DISABLE/STATUS`) |
| `locktest ls01` | 30 `write` + 30 `read` trên 1 pipe riêng biệt → delta `acquisitions == 60` |
| `locktest ls02` | 100 lượt write/read tuần tự 1 CPU → `acquisitions == 200`, `contended == 0`, `failed == 0` |
| `locktest ls03 [--cpus=1\|4]` | 4 worker x 200 ops tranh chấp trên pipe + `sbrk` + `uptime`; với `CPUS=4` bắt buộc `contended > 0` và `failed > 0`; với `CPUS=1` kiểm tra `total_acq > 0` |
| `locktest ls04` | Kiểm tra `id != 0`, không trùng `id`, tên hợp lệ, `contended <= acquisitions` và `failed >= contended` trên toàn bộ snapshot |
| `locktest ls05` | Hai pipe độc lập (15 và 45 writes) + nhiều `proc` lock vẫn có `id` phân biệt và không trộn bộ đếm |
| `locktest ls06` | 3 writer đa nhân cập nhật liên tục trong khi tiến trình chính đọc 150 snapshot liên tiếp, xác nhận `0` bản ghi lỗi |
| `locktest ls07` | Kiểm tra delta tích lũy (`10 -> 35`), reset về `0` logic (`post-reset == 12`) và 30 lượt reset xen kẽ khi 2 writer đang chạy |
| `locktest ls08` | Mở pipe lấp đầy hết `192` slot, xác nhận `dropped` tăng, kernel vẫn chạy pipe thêm bình thường, rồi đóng hết pipe để kiểm tra `count` trở về đúng ban đầu (`leak=0`) và tái sử dụng được slot |
| `locktest contention [--cpus=1\|4]` | Workload trình diễn các lock bị tranh chấp (4 worker x 150 ops) |
| `locktest pulse [ticks] [wait]` | Tạo xung contention nặng trong `ticks` để thử nghiệm trực tiếp với `lockstat delta` |
| `locktest stress` | 1 chu kỳ stress hỗn hợp (fork/exit, pipe, `sbrk`, file I/O, snapshot đồng thời), kiểm tra `leak=0` và `dropped` không đổi |
| `locktest longstress [cycles]` | Chạy `cycles` chu kỳ stress liên tiếp kèm `RESET` xen kẽ, kiểm tra `leak=0` trên từng chu kỳ |
| `locktest bench <light\|contended\|reader> <skip\|off\|on> [iters]` | Benchmark đo wall time/ticks bằng mốc `[BENCH_START]`–`[BENCH_END]` |
