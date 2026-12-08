# Báo cáo đo lường Overhead `lockstat` (Tuần 7)

## 1. Môi trường và cấu hình thực nghiệm
- **Branch / Commit:** `feature/lockstat` (`92c7c9e`)
- **Ngày đo:** 2026-12-06 15:56:54 +0700
- **Compiler:** `riscv64-linux-gnu-gcc (Ubuntu 11.4.0-1ubuntu1~22.04) 11.4.0`
- **QEMU:** `QEMU emulator version 9.0.2 (Debian 1:9.0.2+ds-4ubuntu5.4~backport22.04.202506131633~ubuntu22.04.1)`
- **Host:** `Linux 5.10.16.3-microsoft-standard-WSL2 x86_64`
- **Số lần lặp mỗi điểm dữ liệu:** 7 lần đo xen kẽ (kèm 1 lượt warmup loại bỏ trước mỗi pha build)
- **Độ phân giải đo:** Thời gian thực `wall_ms` đo bằng `time.perf_counter()` giữa mốc `[BENCH_START]` và `[BENCH_END]` (loại bỏ thời gian boot QEMU và in kết quả), kèm `ticks` nhân xv6 (`1 tick ≈ 100 ms`).
- **Công thức % Overhead:** `(T_config - T_baseline) / T_baseline × 100%` (theo mục 11 `AGENTS.md`).

## 2. Mô tả Workload và các cấu hình so sánh
- **Workload `light` (Tải nhẹ / không tranh chấp):** 1 tiến trình thực hiện `8000` vòng lặp (`pipe` write/read + `sbrk(4096)/sbrk(-4096)` + `uptime()`), chạy trên `CPUS=1` và `CPUS=4`.
- **Workload `contended` (Tranh chấp đa nhân):** 4 tiến trình con đồng thời chạy `4000` vòng/worker (`16000` ops tổng) trên `CPUS=4`, tranh chấp `pipe` dùng chung, `kmem.lock` (`sbrk`), `tickslock` (`uptime`), và đóng/mở `pipe` động định kỳ.
- **Workload `reader` (Tranh chấp + Đọc snapshot định kỳ):** Giống `contended`, bổ sung tiến trình thứ 5 liên tục gọi `sys_lockstat()` và kiểm tra toàn vẹn snapshot định kỳ trong suốt thời gian đo.
- **Compile Baseline (`LOCKSTAT=0`):** Biên dịch với `-DLOCKSTAT_NO_INST` (bỏ toàn bộ instrumentation trong `acquire()`, `initlock()`, `unregister_lock()`, tương đương stock xv6).
- **Runtime Disabled (`LOCKSTAT_CTL_DISABLE`):** Binary toolkit chuẩn (`LOCKSTAT=1`), tắt ghi nhận bộ đếm qua `lockstat_ctl(LOCKSTAT_CTL_DISABLE)`.

## 3. Bảng tổng hợp kết quả và % Overhead

| Nhóm Workload | Cấu hình | Wall Mean ± SD (ms) | Median (ms) | Min–Max (ms) | Throughput Mean (ops/s) | Overhead Mean vs Compile Base | Overhead Med vs Compile Base | Overhead Mean vs Runtime Off | Acquires / Contended / Snaps |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| Light (CPUS=1) | Compile Baseline (LOCKSTAT=0) | 1832.1 ± 34.2 | 1828.8 | 1800.7–1902.3 | 4368.0 | 0.00% (base) | 0.00% (base) | - | 0 / 0 / 0 |
| Light (CPUS=1) | Runtime Disabled (CTL_DISABLE) | 1805.9 ± 12.8 | 1800.8 | 1797.0–1833.2 | 4430.0 | -1.43% | -1.53% | 0.00% (ctl_off) | 0 / 0 / 0 |
| Light (CPUS=1) | Lockstat Enabled (CTL_ENABLE) | 1859.4 ± 65.0 | 1849.0 | 1787.1–1967.8 | 4306.9 | +1.49% | +1.11% | +2.96% | 1151312 / 0 / 0 |
| Light (CPUS=4) | Compile Baseline (LOCKSTAT=0) | 1900.5 ± 34.7 | 1884.7 | 1865.9–1948.4 | 4210.5 | 0.00% (base) | 0.00% (base) | - | 0 / 0 / 0 |
| Light (CPUS=4) | Runtime Disabled (CTL_DISABLE) | 1829.2 ± 29.0 | 1820.7 | 1792.0–1865.2 | 4374.5 | -3.76% | -3.39% | 0.00% (ctl_off) | 0 / 0 / 0 |
| Light (CPUS=4) | Lockstat Enabled (CTL_ENABLE) | 1910.8 ± 36.1 | 1909.2 | 1861.8–1974.9 | 4188.0 | +0.54% | +1.30% | +4.46% | 1153987 / 36 / 0 |
| Contended (CPUS=4) | Compile Baseline (LOCKSTAT=0) | 2280.6 ± 59.6 | 2271.2 | 2204.5–2397.2 | 7019.8 | 0.00% (base) | 0.00% (base) | - | 0 / 0 / 0 |
| Contended (CPUS=4) | Runtime Disabled (CTL_DISABLE) | 2151.3 ± 93.1 | 2129.6 | 2065.0–2352.6 | 7448.5 | -5.67% | -6.23% | 0.00% (ctl_off) | 0 / 0 / 0 |
| Contended (CPUS=4) | Lockstat Enabled (CTL_ENABLE) | 2253.8 ± 72.1 | 2226.2 | 2182.9–2368.3 | 7105.3 | -1.17% | -1.98% | +4.76% | 2839863 / 3755 / 0 |
| Contended (CPUS=4) | Lockstat + Periodic Reader | 2237.5 ± 53.2 | 2237.9 | 2176.9–2311.8 | 7154.3 | -1.89% | -1.46% | +4.00% | 2843611 / 3795 / 168 |

## 4. Nhận xét kỹ thuật và giới hạn phép đo
- **Tải nhẹ (`light`, không tranh chấp):** Trên `CPUS=1`, chi phí bật `lockstat` là `+1.49%` theo Mean (`+1.11%` theo Median) so với Compile Baseline, và `+2.96%` so với Runtime Off. Trên `CPUS=4`, mức chênh lệch là `+0.54%` (Mean) / `+1.30%` (Median).
- **Tải tranh chấp cao (`contended`, `CPUS=4`):** Khi bật `lockstat`, chênh lệch so với Compile Baseline là `-1.17%` theo Mean (`-1.98%` theo Median) và `+4.76%` so với Runtime Off, phản ánh chi phí seqlock (`__ATOMIC_SEQ_CST`/`__ATOMIC_RELEASE`) khi cập nhật counter ngay lúc giữ lock.
- **Ảnh hưởng luồng đọc `sys_lockstat()` định kỳ (`~168 snapshots/lượt`):** So với Compile Baseline là `-1.89%` (Mean) / `-1.46%` (Median), chênh `-0.72%` (Mean) / `+0.52%` (Median) so với lúc bật không có reader — cho thấy `lockstat_read_chunk()` theo chunk 8 lock và seqlock lock-free đọc counter không gây nghẽn đáng kể cho worker.
- **Yếu tố nhiễu & giới hạn:** QEMU TCG chạy giả lập trên host WSL2 có dao động tự nhiên từ bộ lập lịch host và dịch khối động (đặc biệt ở workload đa nhân giả lập); độ phân giải `uptime()` trong xv6 là 100 ms/tick nên `time.perf_counter()` trên mốc `[BENCH_START]`–`[BENCH_END]` được dùng làm đồng hồ chính kèm kiểm chứng đối chiếu ticks.

## 5. Dữ liệu thô từng lượt chạy

| Point ID | Run | Wall (ms) | Ticks | Ops | Throughput (ops/s) | Acquires | Contended | Failed Spins | Snaps |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `light1_raw` | 1 | 1835.60 | 18 | 8000 | 4358.24 | 0 | 0 | 0 | 0 |
| `light1_raw` | 2 | 1902.34 | 18 | 8000 | 4205.35 | 0 | 0 | 0 | 0 |
| `light1_raw` | 3 | 1819.29 | 18 | 8000 | 4397.31 | 0 | 0 | 0 | 0 |
| `light1_raw` | 4 | 1800.70 | 17 | 8000 | 4442.73 | 0 | 0 | 0 | 0 |
| `light1_raw` | 5 | 1835.62 | 18 | 8000 | 4358.20 | 0 | 0 | 0 | 0 |
| `light1_raw` | 6 | 1802.02 | 17 | 8000 | 4439.45 | 0 | 0 | 0 | 0 |
| `light1_raw` | 7 | 1828.79 | 18 | 8000 | 4374.47 | 0 | 0 | 0 | 0 |
| `light1_off` | 1 | 1796.95 | 17 | 8000 | 4451.98 | 0 | 0 | 0 | 0 |
| `light1_off` | 2 | 1799.01 | 17 | 8000 | 4446.88 | 0 | 0 | 0 | 0 |
| `light1_off` | 3 | 1833.23 | 18 | 8000 | 4363.89 | 0 | 0 | 0 | 0 |
| `light1_off` | 4 | 1798.35 | 17 | 8000 | 4448.51 | 0 | 0 | 0 | 0 |
| `light1_off` | 5 | 1802.71 | 17 | 8000 | 4437.75 | 0 | 0 | 0 | 0 |
| `light1_off` | 6 | 1810.51 | 18 | 8000 | 4418.64 | 0 | 0 | 0 | 0 |
| `light1_off` | 7 | 1800.76 | 17 | 8000 | 4442.56 | 0 | 0 | 0 | 0 |
| `light1_on` | 1 | 1849.00 | 18 | 8000 | 4326.65 | 1157113 | 0 | 0 | 0 |
| `light1_on` | 2 | 1787.12 | 17 | 8000 | 4476.47 | 1151137 | 0 | 0 | 0 |
| `light1_on` | 3 | 1893.05 | 18 | 8000 | 4225.99 | 1150165 | 0 | 0 | 0 |
| `light1_on` | 4 | 1811.57 | 18 | 8000 | 4416.05 | 1151028 | 0 | 0 | 0 |
| `light1_on` | 5 | 1804.59 | 17 | 8000 | 4433.14 | 1150834 | 0 | 0 | 0 |
| `light1_on` | 6 | 1967.81 | 19 | 8000 | 4065.43 | 1147654 | 0 | 0 | 0 |
| `light1_on` | 7 | 1902.65 | 18 | 8000 | 4204.66 | 1151258 | 0 | 0 | 0 |
| `light4_raw` | 1 | 1948.38 | 19 | 8000 | 4105.98 | 0 | 0 | 0 | 0 |
| `light4_raw` | 2 | 1879.96 | 18 | 8000 | 4255.41 | 0 | 0 | 0 | 0 |
| `light4_raw` | 3 | 1865.91 | 18 | 8000 | 4287.46 | 0 | 0 | 0 | 0 |
| `light4_raw` | 4 | 1870.45 | 18 | 8000 | 4277.05 | 0 | 0 | 0 | 0 |
| `light4_raw` | 5 | 1946.13 | 19 | 8000 | 4110.71 | 0 | 0 | 0 | 0 |
| `light4_raw` | 6 | 1908.29 | 19 | 8000 | 4192.23 | 0 | 0 | 0 | 0 |
| `light4_raw` | 7 | 1884.65 | 18 | 8000 | 4244.81 | 0 | 0 | 0 | 0 |
| `light4_off` | 1 | 1862.38 | 18 | 8000 | 4295.58 | 0 | 0 | 0 | 0 |
| `light4_off` | 2 | 1847.39 | 18 | 8000 | 4330.43 | 0 | 0 | 0 | 0 |
| `light4_off` | 3 | 1808.93 | 18 | 8000 | 4422.52 | 0 | 0 | 0 | 0 |
| `light4_off` | 4 | 1791.99 | 17 | 8000 | 4464.32 | 0 | 0 | 0 | 0 |
| `light4_off` | 5 | 1865.17 | 18 | 8000 | 4289.14 | 0 | 0 | 0 | 0 |
| `light4_off` | 6 | 1807.64 | 18 | 8000 | 4425.67 | 0 | 0 | 0 | 0 |
| `light4_off` | 7 | 1820.69 | 18 | 8000 | 4393.94 | 0 | 0 | 0 | 0 |
| `light4_on` | 1 | 1898.87 | 18 | 8000 | 4213.03 | 1153532 | 49 | 9460 | 0 |
| `light4_on` | 2 | 1909.20 | 19 | 8000 | 4190.24 | 1154671 | 25 | 524 | 0 |
| `light4_on` | 3 | 1885.62 | 18 | 8000 | 4242.64 | 1153861 | 68 | 695 | 0 |
| `light4_on` | 4 | 1911.74 | 19 | 8000 | 4184.67 | 1153440 | 19 | 2351 | 0 |
| `light4_on` | 5 | 1861.78 | 18 | 8000 | 4296.97 | 1154235 | 44 | 253 | 0 |
| `light4_on` | 6 | 1974.91 | 19 | 8000 | 4050.81 | 1154172 | 15 | 20550 | 0 |
| `light4_on` | 7 | 1933.34 | 19 | 8000 | 4137.92 | 1154004 | 33 | 1738 | 0 |
| `cont4_raw` | 1 | 2256.50 | 22 | 16000 | 7090.62 | 0 | 0 | 0 | 0 |
| `cont4_raw` | 2 | 2301.60 | 22 | 16000 | 6951.68 | 0 | 0 | 0 | 0 |
| `cont4_raw` | 3 | 2271.18 | 22 | 16000 | 7044.78 | 0 | 0 | 0 | 0 |
| `cont4_raw` | 4 | 2397.18 | 23 | 16000 | 6674.50 | 0 | 0 | 0 | 0 |
| `cont4_raw` | 5 | 2280.57 | 22 | 16000 | 7015.78 | 0 | 0 | 0 | 0 |
| `cont4_raw` | 6 | 2252.38 | 22 | 16000 | 7103.59 | 0 | 0 | 0 | 0 |
| `cont4_raw` | 7 | 2204.50 | 21 | 16000 | 7257.89 | 0 | 0 | 0 | 0 |
| `cont4_off` | 1 | 2115.96 | 21 | 16000 | 7561.58 | 0 | 0 | 0 | 0 |
| `cont4_off` | 2 | 2064.99 | 20 | 16000 | 7748.23 | 0 | 0 | 0 | 0 |
| `cont4_off` | 3 | 2146.77 | 21 | 16000 | 7453.04 | 0 | 0 | 0 | 0 |
| `cont4_off` | 4 | 2352.64 | 23 | 16000 | 6800.86 | 0 | 0 | 0 | 0 |
| `cont4_off` | 5 | 2103.93 | 20 | 16000 | 7604.81 | 0 | 0 | 0 | 0 |
| `cont4_off` | 6 | 2145.42 | 21 | 16000 | 7457.74 | 0 | 0 | 0 | 0 |
| `cont4_off` | 7 | 2129.61 | 21 | 16000 | 7513.11 | 0 | 0 | 0 | 0 |
| `cont4_on` | 1 | 2226.25 | 22 | 16000 | 7186.97 | 2838623 | 3624 | 164474 | 0 |
| `cont4_on` | 2 | 2182.90 | 21 | 16000 | 7329.69 | 2838593 | 3743 | 154215 | 0 |
| `cont4_on` | 3 | 2188.14 | 21 | 16000 | 7312.13 | 2846325 | 3732 | 240996 | 0 |
| `cont4_on` | 4 | 2368.32 | 23 | 16000 | 6755.83 | 2837863 | 3829 | 153485 | 0 |
| `cont4_on` | 5 | 2209.37 | 22 | 16000 | 7241.90 | 2838931 | 3747 | 135378 | 0 |
| `cont4_on` | 6 | 2272.69 | 22 | 16000 | 7040.10 | 2839092 | 3759 | 146391 | 0 |
| `cont4_on` | 7 | 2328.91 | 23 | 16000 | 6870.17 | 2839620 | 3855 | 202720 | 0 |
| `cont4_rdr` | 1 | 2201.11 | 21 | 16000 | 7269.05 | 2841436 | 3671 | 105698 | 168 |
| `cont4_rdr` | 2 | 2283.48 | 22 | 16000 | 7006.84 | 2841924 | 3602 | 283909 | 168 |
| `cont4_rdr` | 3 | 2270.74 | 22 | 16000 | 7046.15 | 2850172 | 3843 | 184397 | 168 |
| `cont4_rdr` | 4 | 2311.78 | 23 | 16000 | 6921.07 | 2841118 | 4137 | 197608 | 176 |
| `cont4_rdr` | 5 | 2180.47 | 21 | 16000 | 7337.88 | 2848096 | 3793 | 130312 | 168 |
| `cont4_rdr` | 6 | 2176.89 | 21 | 16000 | 7349.94 | 2841201 | 3646 | 141406 | 160 |
| `cont4_rdr` | 7 | 2237.93 | 22 | 16000 | 7149.47 | 2841336 | 3876 | 124131 | 168 |
