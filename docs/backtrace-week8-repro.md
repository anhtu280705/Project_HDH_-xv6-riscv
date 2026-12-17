# Báo cáo xác minh Tuần 8 & Hướng dẫn Build tái lập — Module Backtrace (Sơn)

- **Thành viên:** Trần Thái Sơn (`20233625`)
- **Nhánh:** `feat/backtrace-integration-pr`
- **Mục tiêu Tuần 8 (Code Freeze):** Clean build từ checkout độc lập, kiểm chứng symbol/ELF, chạy kiểm thử liên quan và lưu SHA256 checksum.

## 1. Hướng dẫn Build & Kiểm chứng tái lập (Clean Checkout)

```bash
git clone [https://github.com/anhtu280705/Project_HDH_-xv6-riscv.git](https://github.com/anhtu280705/Project_HDH_-xv6-riscv.git) xv6-repro
cd xv6-repro
git checkout feat/backtrace-integration-pr
make clean
make -j4 kernel/kernel fs.img
make test-ksym
sha256sum kernel/kernel kernel/kernel.base fs.img

## 2. Kết quả xác minh độc lập

    Môi trường, commit & toolchain: Đã ghi nhận tại results/backtrace/week8-env-commit.log

    Clean build: Đã chạy và lưu log tại results/backtrace/week8-clean-build.log

    Symbol verification (make test-ksym): Đã chạy và lưu log tại results/backtrace/week8-test-ksym.log

    SHA256 Checksum (kernel/kernel, kernel/kernel.base, fs.img): Đã ghi nhận tại results/backtrace/week8-checksums.sha256

## 3. Ghi chú Code Freeze

    Phạm vi mã nguồn: Không chỉnh sửa mã nguồn kernel/user trong giai đoạn đóng băng.

    Git tag final: Không tự ý sửa hoặc di chuyển tag final đã chốt.
    

