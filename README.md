# TFT Auto Bot

Giao diện React chạy trong cửa sổ Qt WebEngine của `gui_tool.py`. Bản dựng trong `web/dist` chạy ngoại tuyến, không cần máy chủ, Node.js hay trình duyệt bên ngoài. Giữ cả thư mục này khi sao chép tool. Khi mở, bot chờ bạn quét thiết bị, bấm **Bắt đầu** và xác nhận.

## Mở nhanh trên Windows

Dùng Python 3.11 x64. Mở thư mục `chay` và bấm đúp một trong hai file.

- **01 - Cai thu vien.cmd** tạo môi trường `.venv`, cài các gói trong `requirements.txt` và kiểm tra thư viện.
- **02 - Chay TFT Auto Bot.cmd** mở giao diện. Nếu chưa có môi trường hoặc thiếu thư viện, file này tự gọi bộ cài trước khi mở. Lần cài đầu cần Internet.

Mở MuMu hoặc LDPlayer, bật ADB và đặt TFT nằm ngang 960 × 540. Bấm **Quét thiết bị** rồi **Bắt đầu** trên máy cần chạy. Mở giao diện không tự bắt đầu trận. Tesseract OCR là chương trình riêng để đọc chữ, xem phần cài đặt bên dưới.

## Điều khiển từng máy

Sau khi quét, bấm **Bắt đầu** dưới nhật ký để chạy riêng một máy. **Kết thúc** dừng bot và giữ phiên đăng nhập. **Đăng xuất** yêu cầu xác nhận theo đúng cổng ADB và giữ tiến độ của lượt chưa xong. Dùng **Bắt đầu tất cả** trên thanh chung để chạy cả nhóm. Xem [hướng dẫn từng nút](ok.md).

Để TFT ở sảnh khi bắt đầu. Bot tự tính số trận còn thiếu theo **Nhiệm Vụ Tri Ân** của từng máy. Khi đủ trận, máy chạy riêng sẽ đăng xuất và dừng. Bấm **Bắt đầu** lần nữa để giao lượt mới.

**Bắt đầu tất cả** cũng đọc nhiệm vụ riêng trên mỗi máy. Bot tìm biểu tượng mặt cười tím phía trên nút **CHƠI**, rồi đọc thanh bên dưới của hai nhiệm vụ. Dấu tích ở hàng **Chơi 1 trận** chỉ áp dụng cho hàng đó. Bot đo thanh **Chơi 20 trận** và đối chiếu với bộ đếm bên trái khi Tesseract đọc được số.

## AI giám sát riêng từng máy

Mở lại tool và bấm **Bắt đầu**. Dòng **AI • Đã bật giám sát màn hình độc lập** xác nhận máy đã có một luồng quan sát riêng. Luồng này chạy suốt lượt chơi, kể cả lúc luồng chính bận, với khoảng nghỉ 1,2 giây giữa các lần quét. Mỗi máy cần thêm tài nguyên CPU và băng thông ADB. Đóng tool, kết thúc lượt chơi hoặc dừng máy sẽ kết thúc giám sát. Tạm dừng máy cũng tạm ngừng AI.

Trong `screen_agent.py`, AI dùng bộ ảnh riêng, đối chiếu lệnh vừa gửi với màn hình mới và ghi nhận những chuyển tiếp thành công trong lượt. Khi màn hình lệch khỏi luồng, AI chọn hành động trong danh sách được phép. Ví dụ, nếu mở nhầm Cài đặt ngoài trận, AI nhận diện tiêu đề, mục Chung và hàng Đăng xuất rồi gửi **Quay lại**. Nếu đang cần đọc Tri Ân nhưng bị kẹt ở phòng chờ, AI tìm nút **Trở về**. AI chụp lại ngay trước khi bấm. Khi một luồng đã thao tác, luồng kia phải bỏ tọa độ lấy từ ảnh cũ.

Thông báo **AI •** xuất hiện trong nhật ký của máy và trên thanh thông báo. Khi nhận ra vòng lặp, gặp màn hình lạ kéo dài hoặc không thể khôi phục sau hai lần thử cùng một thao tác, AI yêu cầu kiểm tra và tạm dừng riêng máy đó. Windows sẽ được yêu cầu báo hiệu trên thanh tác vụ. Kiểm tra màn hình rồi bấm **Tiếp tục**. Với bản dòng lệnh, máy sẽ dừng và giữ tiến độ.

AI hoạt động trong luồng chơi. Các bước đăng nhập, xác minh và đăng xuất vẫn do quy trình riêng quản lý. AI không chọn nút chưa biết, không tự thay đổi tài khoản và không ghi ảnh ra đĩa.

## Tự phục hồi khi máy lag hoặc xuất hiện hộp thoại

Mỗi máy tự bật giám sát khi bắt đầu lượt chơi. Nếu vừa cập nhật mã, hãy mở lại giao diện. Không cần cài thêm thư viện. Xem trạng thái và nhật ký trên ô của máy gặp sự cố.

| Hiện tượng | Cách bot xử lý |
| --- | --- |
| Bấm hụt hoặc chuyển màn hình chậm | Quét lại vị trí nút trước khi thử lại. Nếu màn hình vẫn giữ nguyên, tăng khoảng chờ dần tới 30 giây. |
| Không lấy được ảnh | Mỗi lệnh chụp có giới hạn 8 giây. Bot bỏ ảnh cũ, báo **Mất kết nối** sau 5 lần lỗi liên tiếp và tiếp tục thử chụp. |
| Ảnh bàn đấu đứng yên sau thao tác | Dừng chuỗi chạm và chờ ảnh thay đổi. Sau 5 giây, ô máy hiện **Chờ máy phản hồi**. |
| Mất nút Mua XP | Nếu vẫn nhận ra bàn đấu qua ít nhất 3 lần quét trong 15 giây trở lên, bot bỏ qua các bước phụ còn lại và tìm Cài đặt. |
| Hộp thoại mới trên sảnh | Bot tìm khung chữ nhật giữa màn hình và dấu × quen thuộc ở góc phải phía trên. Chỉ đóng khi vị trí dấu × trùng nhau trên hai ảnh liên tiếp. Nếu thấy khung mà không nhận ra nút, bot báo **Cần kiểm tra hộp thoại**. |
| Đã gửi xác nhận đầu hàng | Chờ màn hình kết quả hoặc trở lại luồng ngoài trận rồi mới cộng trận. |

Khi thấy **Cần kiểm tra máy**, hãy xem giả lập và tự xử lý thông báo nếu cần. Trong khi máy vẫn chạy, bot tiếp tục quét và tự tiếp tục khi nhận ra bước tiếp theo. Khi trạng thái chuyển sang **Tạm dừng**, cần bấm **Tiếp tục** sau khi kiểm tra. Bộ nhận diện có thể bỏ sót hộp thoại có bố cục mới hoặc che khuất dấu hiệu ở sảnh.

Mô hình k láng giềng gần nhất (k-NN) trong `flow_supervisor.py` học thời gian chuyển màn hình riêng cho từng bước trên từng máy. Sau ít nhất 3 mẫu, mô hình lấy tối đa 5 lần có thời gian quét tương tự trong 32 mẫu gần nhất để ước lượng thời gian chờ. Mẫu chỉ lưu trong bộ nhớ của lượt chạy. OpenCV nhận diện giao diện bằng các mẫu trong dự án. Bộ giám sát không gửi ảnh ra ngoài.

## Đặt số trận để chạy thử

Bấm biểu tượng **#** cạnh nút sao chép nhật ký trên máy cần thử. Nhập tổng số trận rồi bấm **Áp dụng**. Nếu máy chưa chạy, lựa chọn này chỉ áp dụng cho lượt kế tiếp, kể cả khi bấm **Bắt đầu tất cả**. Để trống rồi bấm **Áp dụng** để hủy số đã đặt trước khi chạy.

Nếu máy đang chạy, hãy nhập tổng lớn hơn số trận đã hoàn thành. Ví dụ, máy đã chơi 1 trận, đặt 3 để chơi thêm 2 trận. Máy tạm dừng nhận thay đổi khi tiếp tục. Những máy khác vẫn tự đọc Tri Ân.

## Tên lượt chạy và lịch sử từng máy

1. Bấm **Bắt đầu** rồi **Tiếp tục**, hoặc **Bắt đầu tất cả** rồi xác nhận. Mỗi máy được cấp một tên riêng như `May02-a1b2c3d4e5`, có kiểm tra trùng trong lịch sử. Tên này chỉ để theo dõi lượt chạy. Đăng nhập trực tiếp trong Riot.
2. Ở sảnh, bot mở **Nhiệm Vụ Tri Ân**, đọc dòng 20 trận hai lần, bấm **Trở về** và chờ thấy **CHƠI**. Ví dụ, 9/20 còn 11 trận. Lượt mới hiển thị 0/11. Nếu tiếp tục lượt đã ghi 3 trận, máy hiển thị 3/14. Khi thanh đã đầy và có dấu tích, bot bỏ qua bước chơi. Nếu đang ở phòng chờ hoặc màn hình chọn chế độ, bot tìm đường về sảnh trước. Nếu chưa đọc được, bot tự quét lại và không bắt đầu trận mới. Nếu game hiện hộp thoại chặn đường về, bạn có thể tự về sảnh để bot tiếp tục.
3. Mở thẻ **Tài khoản** để xem tên, cổng máy, tiến độ và thời gian cập nhật. Khi đủ trận, bot về phòng chờ, đăng xuất rồi cập nhật **Hoàn tất** và dừng trên máy đó. Nếu bot đang **Chờ đăng xuất**, hãy đăng xuất trong game trước khi bấm **Đã đăng xuất**.
4. Mỗi lần bắt đầu sẽ tạo tên mới. Để tiếp tục lượt dở, chọn **Dùng lại tên cũ** trên cùng máy, nhập tên đã lưu rồi xác nhận. Lựa chọn này có khi bạn chưa đặt số trận thử nghiệm cho lượt tiếp theo.

Trong thẻ **Tài khoản**, số thứ tự đánh theo các lượt đang hiển thị. Tên, số thứ tự và thanh tiến độ dùng chung màu cho cùng một user. Dùng ô tìm kiếm để lọc theo tên hoặc cổng máy. Các nút trạng thái đếm số lượt khớp với từ khóa. Cuối bảng là tổng số tài khoản riêng biệt, số lượt và số trận theo bộ lọc đang chọn.

Lịch sử lưu cục bộ ở `%LOCALAPPDATA%\TFTAutoBot\runs.sqlite3`. Tool không cần đọc hoặc ghi `acc.txt`. Khi chạy cả nhóm, từng máy vẫn có lịch sử riêng và giữ đăng nhập khi đủ trận.

## Quản lý tài khoản Excel

Nếu đã cài tool từ trước, chạy một lần trong PowerShell ở thư mục dự án.

~~~powershell
.\.venv\Scripts\python.exe -m pip install openpyxl
~~~

1. Chọn **Tài khoản → Nhập Excel** rồi mở file .xlsx. Mỗi dòng có tên tài khoản ở cột A và mật khẩu ở cột B. Có thể bắt đầu ngay từ dòng 1 hoặc dùng tiêu đề **Tài khoản** và **Mật khẩu**. Đặt hai cột ở định dạng **Text** trước khi nhập dữ liệu để Excel giữ nguyên số 0 ở đầu.
2. Tool đọc các trang tính đang hiện và bỏ qua dòng trống. Dòng thiếu dữ liệu hoặc chứa công thức sẽ khiến tool báo vị trí để sửa trước khi lưu cả đợt. Tên Excel trùng nhau được so sánh không phân biệt chữ hoa và chữ thường. Tool giữ dòng đầu tiên đã lưu, kể cả mật khẩu và tiến độ.
3. Tài khoản mới nằm trong **Chưa chạy**. Bấm biểu tượng mắt để xem hoặc ẩn mật khẩu từng dòng. Đăng nhập đúng tài khoản trong TFT, bấm **Chọn máy** trên dòng tương ứng, chọn máy và xác nhận. Có thể quét máy ngay trong hộp chọn. Để tiếp tục tài khoản đã dừng, chọn lại máy từ chính dòng đó.
4. Khi đủ trận, tài khoản Excel tự chuyển sang **Hoàn tất**, kể cả khi máy vẫn đang đăng xuất. Chạy trực tiếp ở thẻ **Theo dõi** vẫn tạo tên riêng cho lượt mới.
5. Chọn trạng thái, tìm theo tên hoặc cổng máy nếu cần, rồi bấm **Xuất Excel**. File chứa toàn bộ kết quả trên mọi trang của bộ lọc. Chọn **Kèm mật khẩu chưa mã hóa** để ghi mật khẩu vào cột B. Các lượt tự tạo tên luôn để trống cột này.
6. Bấm thùng rác để xóa một dòng hoặc **Xóa tất cả** để xóa mọi dòng, kể cả lịch sử và tài khoản đang bị lọc. Tool yêu cầu xác nhận và chỉ cho xóa khi các dòng cần xóa đã dừng. File gốc vẫn giữ nguyên.

**Lưu ý riêng tư** — Mật khẩu lưu dạng văn bản trong cơ sở dữ liệu trên máy và trong file xuất nếu chọn kèm mật khẩu. Nút mắt chỉ che nội dung trên màn hình. Hãy giữ các file này ở nơi riêng tư. Git chỉ chuyển mã nguồn và giao diện, mỗi máy có dữ liệu riêng.

## Phát triển giao diện

Mã nguồn nằm ở `web/src/main.jsx` và `web/src/style.css`. Bộ điều khiển [Liquid Glass UI](https://github.com/bilalgursen/liquid-glass/tree/eb79ea775ff7f099145a2731c4468dc756337fbf/src/components/liquid-glass) được giữ nguyên trong `web/src/components/liquid-glass`. Giấy phép MIT nằm tại `web/LICENSE-liquid-glass`. Font Inter và các thư viện dùng trong giao diện có giấy phép đi kèm tại `web/dist/licenses`.

Chỉ cần Node.js khi sửa giao diện. Bản này được dựng bằng Node.js 24 và npm 11. Chạy các lệnh sau từ thư mục chứa `gui_tool.py`.

```powershell
Set-Location web
npm ci
npm run build
Set-Location ..
.\.venv\Scripts\python.exe -B -m unittest -v test_glass test_resume test_roster test_flow_supervisor test_screen_agent test_pengu test_tribute
```

Mở giao diện bằng Python để có kênh liên lạc nội bộ với ADB. Kiểm thử dùng các máy mô phỏng, tệp tài khoản tạm và kiểm tra WebGL2 trên Windows.

## Cài đặt trên Windows

Mở PowerShell tại thư mục dự án, sau đó chạy:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
winget install --id UB-Mannheim.TesseractOCR --exact --silent --accept-package-agreements --accept-source-agreements
```

Tesseract OCR là chương trình riêng; cài gói `pytesseract` không thay thế bước cài Tesseract. `tool.py` hiện cấu hình executable tại:

```text
C:\Program Files\Tesseract-OCR\tesseract.exe
```

## Chạy giao diện

Từ thư mục dự án, chạy:

```powershell
.\.venv\Scripts\python.exe gui_tool.py
```

Hoặc kích hoạt môi trường trước rồi chạy bằng `python`:

```powershell
.\.venv\Scripts\Activate.ps1
python gui_tool.py
```

Hãy dùng Python trong `.venv`; lệnh `python gui_tool.py` khi chưa kích hoạt môi trường có thể gọi một Python khác và báo thiếu `PySide6`.

## Kiểm tra cài đặt

```powershell
.\.venv\Scripts\python.exe -c "import PySide6.QtWebEngineWidgets, cv2, numpy, pytesseract, openpyxl; print('Python libraries OK')"
& 'C:\Program Files\Tesseract-OCR\tesseract.exe' --version
```
