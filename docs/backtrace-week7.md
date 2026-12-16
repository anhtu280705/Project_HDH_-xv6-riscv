# BÁO CÁO TUẦN 7 – MODULE BACKTRACE

## 1. Mục tiêu thực hiện

Trong tuần 7, nhiệm vụ của module Backtrace tập trung vào việc kiểm
thử hồi quy cuối cùng, xác minh bảng ký hiệu, hoàn thiện tài liệu
kiến trúc và đánh giá những giới hạn của giải pháp.

Các công việc chính:

- Kiểm tra khả năng truy vết ngăn xếp khi chủ động gọi lệnh bttest.
- Kiểm tra khả năng truy vết ngăn xếp khi kernel xảy ra panic.
- Xác minh bảng ký hiệu được tạo và liên kết chính xác vào kernel.
- Chạy lại các kiểm thử sau khi làm sạch và biên dịch kernel từ đầu.
- Lưu lại kết quả kiểm thử ban đầu và kết quả sau khi hoàn thiện.

## 2. Kiến trúc và nguyên lý hoạt động

### 2.1. Các thành phần chính

Module Backtrace gồm các thành phần:

- kernel/backtrace.c: thực hiện quá trình duyệt ngăn xếp và in dấu vết.
- kernel/ksym.c: tra cứu tên hàm và độ lệch địa chỉ.
- kernel/ksym.h: khai báo cấu trúc và giao diện tra cứu ký hiệu.
- kernel/printk.c: gọi Backtrace khi kernel xảy ra panic.
- tools/gen_ksym.py: tạo bảng ký hiệu từ file kernel tạm.
- tools/verify_ksym.py: xác minh bảng ký hiệu trong kernel cuối cùng.

### 2.2. Luồng thực hiện Backtrace

Module có hai đường thực hiện chính.

**Trường hợp 1: Kiểm thử chủ động**

Khi người dùng nhập lệnh bttest trong xv6, luồng gọi hàm diễn ra như sau:

bttest → sys_bttest() → backtrace_test()
→ backtrace_level1() → backtrace_level2() → backtrace()

**Trường hợp 2: Kernel xảy ra panic**

Khi kernel gặp lỗi nghiêm trọng, hàm panic() trong kernel/printk.c
sẽ in thông báo lỗi và gọi backtrace() để hiển thị dấu vết ngăn xếp.

Luồng thực hiện:

panic() → backtrace() → kiểm tra frame
→ đọc địa chỉ trả về → tra cứu ksym_lookup()
→ in tên hàm và độ lệch địa chỉ.

### 2.2.1. Sơ đồ kiến trúc Backtrace

~~~mermaid
flowchart TD
    A["Lệnh bttest"] --> B["sys_bttest()"]
    B --> C["backtrace_test()"]
    C --> D["backtrace_level1()"]
    D --> E["backtrace_level2()"]
    E --> G["backtrace()"]

    F["Kernel xảy ra panic"] --> H["panic()"]
    H --> G

    G --> I["Đọc frame pointer và stack pointer"]
    I --> J["Kiểm tra frame hiện tại"]
    J --> K["Đọc previous_fp và return_address"]
    K --> L["ksym_lookup(return_address - 1)"]
    L --> M["In tên hàm và offset hoặc địa chỉ unknown"]
    M --> N["Kiểm tra liên kết frame tiếp theo"]
    N --> O["Cập nhật frame pointer sang frame trước"]
    O --> J
~~~

### 2.2.2. Sơ đồ tạo và xác minh bảng ký hiệu

~~~mermaid
flowchart TD
    A["Các đối tượng kernel"] --> B["Tạo kernel.base"]
    B --> C["tools/gen_ksym.py"]
    C --> D["kernel/ksymtab.S"]
    D --> E["Biên dịch kernel/ksymtab.o"]
    A --> F["Liên kết kernel cuối"]
    E --> F
    F --> G["kernel/kernel"]
    G --> H["tools/verify_ksym.py"]
    H --> I["Xác minh bảng ký hiệu"]
~~~


### 2.3. Nguyên lý duyệt ngăn xếp

Hàm read_fp() đọc frame pointer từ thanh ghi s0 của kiến trúc RISC-V.

Phạm vi ngăn xếp hiện tại được xác định dựa trên stack pointer
và kích thước trang PGSIZE.

Trước khi đọc dữ liệu của một frame, chương trình kiểm tra:

- Frame pointer nằm trong phạm vi ngăn xếp hợp lệ.
- Frame pointer cách giới hạn dưới ít nhất 16 byte.
- Địa chỉ frame pointer được căn chỉnh theo 8 byte.

Sau khi frame hiện tại hợp lệ, chương trình đọc:

- frame[-2]: frame pointer của hàm gọi trước đó.
- frame[-1]: địa chỉ trả về của hàm hiện tại.

Địa chỉ trả về được đưa vào ksym_lookup() để tìm tên hàm tương ứng.
Nếu tìm thấy, chương trình in tên hàm cùng độ lệch địa chỉ.
Nếu không tìm thấy, chương trình in địa chỉ thô và đánh dấu unknown.

Quá trình tiếp tục cho đến khi gặp frame không hợp lệ,
địa chỉ trả về bằng 0 hoặc liên kết frame tiếp theo không hợp lệ.

## 3. Quy trình tạo và xác minh bảng ký hiệu

Quá trình tạo bảng ký hiệu được tích hợp vào Makefile.

Các bước thực hiện:

1. Liên kết các đối tượng kernel cùng bảng ký hiệu tạm để tạo kernel.base.
2. Chạy tools/gen_ksym.py trên kernel.base.
3. Sinh file kernel/ksymtab.S chứa địa chỉ, kích thước và tên ký hiệu.
4. Biên dịch file này thành kernel/ksymtab.o.
5. Liên kết các đối tượng kernel với bảng ký hiệu vừa tạo để sinh kernel/kernel.
6. Chạy tools/verify_ksym.py để xác minh bảng ký hiệu trong kernel cuối.

Công cụ tạo bảng ký hiệu hỗ trợ định dạng ELF64 little-endian.
Các hàm được chọn sẽ được sắp xếp theo địa chỉ trước khi đưa vào bảng.

Công cụ xác minh kiểm tra thông tin ELF, section .ksym,
số lượng ký hiệu, địa chỉ, kích thước và tên của từng ký hiệu.

## 4. Kết quả kiểm thử

### 4.1. Kiểm thử Backtrace chủ động

Sau khi khởi động xv6 bằng QEMU và nhập lệnh bttest,
chương trình thu được các frame:

- backtrace_level2+0xb
- backtrace_level1+0xb
- sys_bttest+0xb
- syscall+0x39
- usertrap+0xa5

Kết quả kiểm tra:

- backtrace_validation_test: PASS
- ksym_test: PASS

Điều này cho thấy chương trình có thể duyệt chuỗi lời gọi hàm
và tra cứu tên ký hiệu thành công trong trường hợp kiểm thử chủ động.

### 4.2. Kiểm thử Backtrace khi kernel panic

Sau khi nhập lệnh panic_test, kernel hiển thị:

- panic+0x41
- sys_panic_test+0x13
- syscall+0x39
- usertrap+0xa5

Kết quả cho thấy hàm panic() đã gọi Backtrace thành công
và dấu vết ngăn xếp được in ra trước khi kernel dừng hoạt động.

### 4.3. Kiểm thử bộ xác minh bảng ký hiệu

Kết quả chạy công cụ xác minh trên kernel cuối:

Symbol verifier: PASS (191 symbols checked in kernel/kernel)

Kết quả kiểm thử hồi quy:

- ELF hợp lệ được chấp nhận.
- Phát hiện sai lệch địa chỉ ký hiệu.
- Phát hiện sai lệch kích thước ký hiệu.
- Phát hiện sai tên ký hiệu.
- Phát hiện con trỏ tên ký hiệu không hợp lệ.
- Phát hiện file không phải ELF.
- Phát hiện ELF không đúng định dạng hỗ trợ.
- Phát hiện ELF không đúng thứ tự byte hỗ trợ.
- Phát hiện section header không hợp lệ.
- Phát hiện section .ksym không phải PROGBITS.
- Phát hiện kích thước section .ksym không hợp lệ.
- Phát hiện số lượng ký hiệu không khớp.

Tổng cộng: 12/12 kiểm tra PASS.

### 4.4. So sánh kết quả trước và sau khi biên dịch sạch

Các kiểm thử được thực hiện hai lần:

- Baseline: kiểm tra trên trạng thái build ban đầu.
- Final: làm sạch các sản phẩm biên dịch, biên dịch lại và kiểm thử.

Kết quả:

| Nội dung | Baseline | Final |
|---|---|---|
| bttest | PASS | PASS |
| backtrace_validation_test | PASS | PASS |
| ksym_test | PASS | PASS |
| panic_test | PASS | PASS |
| Symbol verifier | 191 symbols PASS | 191 symbols PASS |
| ELF regression | 12/12 PASS | 12/12 PASS |

Kết quả sau khi biên dịch sạch trùng khớp với kết quả baseline.
Điều này xác nhận các chức năng Backtrace và bảng ký hiệu
vẫn hoạt động đúng sau khi xây dựng lại kernel.

## 5. Các giới hạn của giải pháp

Mặc dù các kiểm thử đều đạt yêu cầu, module Backtrace vẫn có
một số giới hạn:

1. Phụ thuộc kiến trúc:
   Cách duyệt ngăn xếp dựa trên quy ước frame pointer của RISC-V,
   đặc biệt là việc sử dụng thanh ghi s0.

2. Phụ thuộc bố cục ngăn xếp:
   Chương trình xác định phạm vi ngăn xếp dựa trên trang chứa
   stack pointer hiện tại. Vì vậy, cách triển khai này không phải
   bộ truy vết tổng quát cho mọi kiến trúc hoặc mọi bố cục stack.

3. Khả năng kiểm tra frame có giới hạn:
   Việc kiểm tra phạm vi địa chỉ, căn chỉnh và thứ tự frame pointer
   giúp hạn chế truy cập sai, nhưng không chứng minh mọi vùng nhớ
   hợp lệ về địa chỉ đều chứa frame thực sự.

4. Có thể dừng truy vết sớm:
   Khi gặp frame không hợp lệ, liên kết frame sai hoặc địa chỉ trả về
   bằng 0, chương trình sẽ dừng. Vì vậy, kết quả có thể chỉ là
   một phần của toàn bộ chuỗi lời gọi.

5. Bảng ký hiệu tĩnh:
   Các ký hiệu được tạo và liên kết vào kernel khi biên dịch.
   Cơ chế hiện tại chưa hỗ trợ đăng ký ký hiệu động cho module.

6. Giới hạn định dạng ELF:
   Công cụ tạo bảng ký hiệu hiện hỗ trợ ELF64 little-endian,
   chưa hỗ trợ ELF32 hoặc ELF big-endian.

7. Không xác định được mọi địa chỉ:
   Khi địa chỉ không thuộc phạm vi của ký hiệu đã biết,
   chương trình chỉ có thể in địa chỉ thô và đánh dấu unknown.

Các kiểm thử frame validation sử dụng địa chỉ giả lập để kiểm tra
logic xác thực. Chúng không cố ý truy cập vùng nhớ stack bị hỏng
và không chứng minh khả năng chống lại mọi dạng stack corruption.

## 6. Kết luận

Trong tuần 7, module Backtrace đã hoàn thành việc kiểm thử hồi quy,
xác minh bảng ký hiệu và xây dựng tài liệu kiến trúc.

Kết quả kiểm thử trên kernel sau khi biên dịch sạch:

- Backtrace chủ động: PASS.
- Backtrace khi panic: PASS.
- Kiểm tra frame và liên kết frame: PASS.
- Kiểm tra tra cứu ký hiệu: PASS.
- Xác minh 191 ký hiệu trong kernel: PASS.
- 12 kiểm tra hồi quy của bộ xác minh ELF: PASS.

Kết quả baseline và final tương đồng, cho thấy chức năng Backtrace
được duy trì ổn định sau khi biên dịch lại toàn bộ kernel.

Module hiện đáp ứng mục tiêu cung cấp dấu vết ngăn xếp có khả năng
hiển thị tên hàm và độ lệch địa chỉ trong quá trình kiểm thử
cũng như khi kernel xảy ra panic.
