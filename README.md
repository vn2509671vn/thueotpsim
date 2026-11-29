# T-Roblox Group — Website Thuê Số Điện Thoại Nước Ngoài Xác Minh Roblox

Hệ thống web Django 5.x + PostgreSQL cho phép người dùng nạp tiền (thẻ cào tự động / chuyển khoản qua Discord), thuê số điện thoại Mỹ từ 5sim.net để nhận mã SMS xác minh tài khoản Roblox, quản lý ví giao dịch dạng sổ cái bất biến (`Transaction`), và bảng quản trị riêng (`/manage/`).

---

## 1. Cấu trúc thư mục chính

- `config/` — Cấu hình Django (`settings.py`, `urls.py`, `wsgi.py`).
- `core/` — Trang chủ `/`, `/healthz`, `/internal/tick/`, và cấu hình động `SiteSetting`.
- `accounts/` — Tài khoản `User` tùy biến, đăng ký, đăng nhập, middleware khóa tài khoản & bắt buộc đổi mật khẩu.
- `wallet/` — Sổ cái giao dịch `Transaction`, hàm nguyên tử `wallet.services.apply()`, lệnh đối soát `reconcile_balances`.
- `providers/` — Kết nối API bên thứ 3 (`fivesim.py`, `card_provider.py`).
- `topup/` — Nạp thẻ cào, callback từ cổng thẻ, nạp chuyển khoản.
- `rental/` — Thuê số 5sim, nhận SMS realtime (polling), hoàn tiền tự động khi hủy/hết hạn.
- `manage_panel/` — Bảng quản trị `/manage/` dành riêng cho nhân viên (`is_staff=True`) và `AuditLog`.

---

## 2. Cài đặt & chạy thử trên máy cá nhân (Local Setup)

Yêu cầu: **Python 3.12+**

```bash
# 1. Tạo và kích hoạt môi trường ảo
python -m venv .venv
# Windows (PowerShell):
.venv\Scripts\Activate.ps1
# Linux/macOS:
# source .venv/bin/activate

# 2. Cài đặt thư viện
pip install -r requirements.txt

# 3. Tạo file .env từ mẫu
cp .env.example .env

# 4. Chạy migration (mặc định dùng SQLite nếu DATABASE_URL để trống)
python manage.py migrate

# 5. Tạo tài khoản admin (staff + superuser)
python manage.py createsuperuser

# 6. Chạy server phát triển
python manage.py runserver
```

Truy cập:
- Trang chủ: `http://127.0.0.1:8000/`
- Bảng quản trị riêng: `http://127.0.0.1:8000/manage/`
- Django Admin: `http://127.0.0.1:8000/admin/` (hoặc đường dẫn `ADMIN_URL_PATH` trong `.env`)

---

## 3. Cấu hình biến môi trường (`.env`)

Sao chép `.env.example` thành `.env` và điền các giá trị phù hợp:

| Biến | Ý nghĩa |
| --- | --- |
| `SECRET_KEY` | Chuỗi bí mật Django (bắt buộc đổi khi lên production). |
| `DEBUG` | `True` khi dev, `False` khi deploy production. |
| `ALLOWED_HOSTS` | Danh sách domain được phép, phân cách bởi dấu phẩy (VD: `example.com,localhost`). |
| `DATABASE_URL` | Chuỗi kết nối PostgreSQL (để trống khi chạy local để dùng SQLite `db.sqlite3`). |
| `ADMIN_URL_PATH` | Đường dẫn Django Admin mặc định (`admin/`). Nên đổi thành chuỗi khó đoán trên production. |
| `TICK_TOKEN` | Token bí mật để xác thực endpoint `/internal/tick/?token=...`. |
| `FIVESIM_API_KEY` | API Key của tài khoản 5sim.net. |
| `FIVESIM_COUNTRY` | Quốc gia thuê số (mặc định `usa`). |
| `FIVESIM_OPERATOR` | Nhà mạng 5sim (mặc định `any`). |
| `FIVESIM_PRODUCT` | Dịch vụ cần xác minh (mặc định `roblox`). |
| `CARD_PARTNER_ID` | Partner ID từ cổng gạch thẻ (`chargingws/v2`). |
| `CARD_PARTNER_KEY` | Partner Key dùng để ký MD5 và xác thực callback thẻ cào. |
| `CARD_API_BASE` | URL gốc của cổng gạch thẻ (VD: `https://thesieure.com`). |
| `CARD_CALLBACK_URL` | URL nhận callback từ cổng thẻ (`https://<domain>/api/card/callback/`). |
| `FERNET_KEY` | Khóa Fernet 32-byte base64 để mã hóa mã thẻ cào trong DB. Tạo bằng:<br>`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |
| `SENTRY_DSN` | (Tùy chọn) DSN của Sentry để theo dõi lỗi production. |
| `DJANGO_SUPERUSER_*` | (Tùy chọn) Thông tin tạo superuser tự động khi cần. |

---

## 4. Chạy kiểm thử (`pytest`)

```bash
pytest
```

Hoặc chạy kiểm tra hệ thống Django:

```bash
python manage.py check
```

---

## 5. Đối soát số dư ví (`reconcile_balances`)

Mọi biến động số dư đều đi qua `wallet.services.apply()` và ghi vào bảng `Transaction`. Để kiểm tra tính toàn vẹn giữa `User.balance` và tổng `Transaction.amount` của toàn bộ người dùng:

```bash
python manage.py reconcile_balances
```

Nếu có sai lệch, lệnh sẽ in chi tiết từng user bị lệch và thoát với mã lỗi khác 0. Nên chạy định kỳ hoặc sau các sự cố bất thường.

---

## 6. Hướng dẫn chi tiết thiết lập Database PostgreSQL miễn phí vĩnh viễn trên Supabase

> [!TIP]
> **Tại sao nên dùng Supabase thay vì Render PostgreSQL Free?**
> - Database PostgreSQL miễn phí trên Render.com **tự động bị xóa sạch hoàn toàn sau 30 ngày**, gây mất dữ liệu người dùng và số dư ví.
> - **Supabase** cung cấp gói Free Tier PostgreSQL 500MB vĩnh viễn không bị xóa. Hệ thống dự án đã tích hợp sẵn cơ chế gọi `/internal/tick/` mỗi phút (truy vấn DB định kỳ), giúp Database Supabase luôn ở trạng thái "Active" (không bị auto-pause sau 7 ngày không hoạt động).

### Bước 1: Đăng ký / Đăng nhập Supabase
1. Truy cập [supabase.com](https://supabase.com) và chọn **Sign In** (có thể đăng nhập nhanh bằng tài khoản GitHub).
2. Tại màn hình Dashboard, bấm nút **"New project"** (hoặc chọn Organization rồi bấm **"New project"**).

### Bước 2: Tạo Project mới
Điền thông tin khởi tạo dự án:
- **Name**: Nhập tên gợi nhớ dự án, ví dụ: `troblox-db`.
- **Database Password**: Nhập mật khẩu cơ sở dữ liệu mạnh hoặc bấm **Generate a password**.
  > [!IMPORTANT]
  > **Lưu lại mật khẩu này ngay vào ghi chú an toàn!** Supabase không lưu trữ mật khẩu dưới dạng nhìn thấy được sau khi tạo, bạn sẽ cần mật khẩu này để ghép vào chuỗi kết nối `DATABASE_URL`.
  > Nếu mật khẩu chứa các ký tự đặc biệt (như `@`, `#`, `:`, `/`, `%`, `?`), bạn cần URL-encode (ví dụ `@` đổi thành `%40`, `#` đổi thành `%23`) hoặc đơn giản nhất là chỉ sử dụng chữ cái hoa/thường và chữ số (ví dụ: `TrobloxSecurePass2026`).
- **Region**: Chọn khu vực gần với server web nhất để giảm độ trễ (latency):
  - Khuyến nghị chọn: **Singapore (`ap-southeast-1`)** (tương thích tối ưu nếu Render web service cũng đặt tại Singapore).
- **Pricing Plan**: Chọn **Free** ($0/month).
- Bấm **Create new project** và đợi khoảng 1-2 phút để Supabase cấp phát database.

### Bước 3: Lấy chuỗi kết nối (Connection String) trong giao diện Supabase
1. Trên thanh menu bên trái của Dashboard Supabase, bấm vào biểu tượng bánh răng **Project Settings** (Cài đặt dự án).
2. Chọn mục **Database** trong danh sách cài đặt.
3. Cuộn xuống phần **Connection parameters** hoặc **Connection string**:
   - Chọn tab **URI**.
   - Tại mục **Mode**, Supabase hỗ trợ 2 chế độ Pooler:
     - **Session mode (Port 5432)** *(Khuyên dùng tối ưu cho Django)*: Kết nối thông qua Supabase Pooler IPv4 tương thích 100% với prepared statements và ORM của Django.
     - **Transaction mode (Port 6543)**: Hệ thống cũng đã được cấu hình tự động nhận diện port 6543 để bật `DISABLE_SERVER_SIDE_CURSORS = True`.
     - *(Lưu ý: Chế độ Direct Connection `db.[ref].supabase.co:5432` yêu cầu mạng máy chủ hỗ trợ IPv6. Khi deploy trên Render hoặc chạy local, sử dụng domain Pooler `aws-0-[region].pooler.supabase.com` sẽ luôn hoạt động thông suốt trên cả IPv4 và IPv6).*

### Bước 4: Định dạng chuỗi URI `DATABASE_URL` chuẩn
Chuỗi kết nối hoàn chỉnh có dạng:
```text
postgresql://postgres.[project-ref]:[YOUR-PASSWORD]@aws-0-[region].pooler.supabase.com:5432/postgres?sslmode=require
```
**Trong đó:**
- `postgres.[project-ref]`: Tên người dùng database (Supabase sinh tự động theo mã dự án của bạn, ví dụ `postgres.abcdefghijklmnop`).
- `[YOUR-PASSWORD]`: Mật khẩu database bạn đã lưu ở Bước 2.
- `aws-0-[region].pooler.supabase.com`: Máy chủ pooler (ví dụ: `aws-0-ap-southeast-1.pooler.supabase.com`).
- `5432`: Cổng kết nối Session Pooler (hoặc `6543` nếu dùng Transaction mode).
- `/postgres`: Tên database mặc định.
- `?sslmode=require`: Tham số bắt buộc để mã hóa bảo mật đường truyền SSL.

> [!WARNING]
> Nếu mật khẩu của bạn có ký tự đặc biệt như `@` (ví dụ `Pass@123`), chuỗi URI sẽ bị lỗi phân tích cú pháp vì dấu `@` được hiểu là ngăn cách giữa password và host. Hãy mã hóa `%40` (thành `Pass%40123`) hoặc đặt mật khẩu chỉ gồm chữ và số.

### Bước 5: Kiểm tra kết nối từ máy tính cá nhân (Local Test)
Để đảm bảo chuỗi kết nối chính xác và tạo bảng ban đầu:
1. Mở file `.env` trên máy của bạn và điền `DATABASE_URL`:
   ```env
   DATABASE_URL=postgresql://postgres.your-ref:your-password@aws-0-ap-southeast-1.pooler.supabase.com:5432/postgres?sslmode=require
   ```
2. Chạy lệnh migrate để tạo toàn bộ bảng trên Supabase:
   ```bash
   python manage.py migrate
   ```
3. Tạo tài khoản quản trị viên đầu tiên trên database Supabase:
   ```bash
   python manage.py createsuperuser
   ```
4. Mở trang quản trị Supabase -> **Table Editor** trên trình duyệt để kiểm tra: bạn sẽ thấy toàn bộ các bảng của Django (`accounts_user`, `wallet_transaction`, `rental_rentorder`,...) đã được khởi tạo thành công.

### Bước 6: Cấu hình `DATABASE_URL` trên Render.com
1. Truy cập vào Dashboard [render.com](https://dashboard.render.com).
2. Chọn Web Service của bạn (hoặc thực hiện khi tạo mới qua Blueprint `render.yaml`).
3. Vào tab **Environment**:
   - Tìm biến `DATABASE_URL`.
   - Dán toàn bộ chuỗi URI Supabase đã kiểm tra ở Bước 4 vào ô giá trị (Value).
   - Bấm **Save Changes**.
4. Render sẽ tự động trigger deploy lại. Khi build, Render sẽ tự động chạy lệnh `python manage.py migrate` kết nối thẳng đến Supabase.

### Cơ chế chống "Ngủ đông" (Prevent Auto-pause) vĩnh viễn
- Gói Supabase Free sẽ tạm dừng (pause) dự án nếu sau 7 ngày không có bất kỳ truy vấn nào.
- Tuy nhiên, dự án này đã có endpoint `/internal/tick/` được gọi định kỳ **1 phút/lần** (qua cron-job.org / UptimeRobot thiết lập ở Mục 8 bên dưới).
- Mỗi lần tick được gọi, hệ thống sẽ thực hiện truy vấn kiểm tra thẻ và đơn thuê trên database, do đó **database Supabase sẽ liên tục hoạt động và không bao giờ bị tạm dừng**.

---

## 7. Hướng dẫn chi tiết Deploy lên Render.com (Từng bước bấm tay hoặc Blueprint)

Có 2 cách deploy lên Render. Dưới đây là hướng dẫn chi tiết theo cả 2 cách:

### Cách 1: Tạo thủ công Web Service (Khuyên dùng - Dễ kiểm soát nhất)

1. Truy cập [https://dashboard.render.com](https://dashboard.render.com) -> Bấm **New +** -> Chọn **Web Service**.
2. Chọn **Build and deploy from a Git repository** -> Kết nối tài khoản GitHub -> Chọn repository `vn2509671vn/thueotpsim`.
3. Điền các trường cấu hình cơ bản:
   - **Name**: `troblox-otp` (hoặc tên tùy bạn chọn).
   - **Region**: `Singapore` (để cùng khu vực với Supabase database đã tạo ở Singapore, tốc độ nhanh nhất).
   - **Branch**: `main`.
   - **Root Directory**: Để trống.
   - **Runtime**: `Python 3`.
   - **Build Command**:
     ```bash
     pip install -r requirements.txt && python manage.py collectstatic --noinput && python manage.py migrate
     ```
   - **Start Command**:
     ```bash
     gunicorn config.wsgi:application --workers 2 --threads 4 --timeout 60
     ```
   - **Instance Type**: Chọn **Free** ($0/month).

4. Bấm mở rộng phần **Advanced**:
   - **Health Check Path**: Điền `/healthz`.
   - **Auto-Deploy**: `Yes` (tự động deploy mỗi khi bạn push code lên GitHub).

5. Thêm các biến môi trường (**Environment Variables**) trong tab **Environment**:
   Bấm **Add Environment Variable** cho từng dòng:

   | Key | Value (Mẫu) | Ghi chú |
   |---|---|---|
   | `DEBUG` | `False` | Bắt buộc False ở Production |
   | `SECRET_KEY` | *(Tự sinh chuỗi ngẫu nhiên dài >= 50 ký tự)* | Khóa bí mật Django |
   | `ALLOWED_HOSTS` | `*.onrender.com` | Hoặc domain Render cụ thể: `troblox-otp.onrender.com` |
   | `DATABASE_URL` | `postgresql://postgres.[REF]:[PASS]@aws-0-ap-southeast-1.pooler.supabase.com:5432/postgres?sslmode=require` | Chuỗi kết nối Supabase ở Mục 6 |
   | `ADMIN_URL_PATH` | `manage-secret-zone/` | Đường dẫn admin Django khó đoán |
   | `TICK_TOKEN` | `your_secret_tick_token_here_123` | Token để cron-job ping giữ thức |
   | `FIVESIM_API_KEY` | `eyJhbGciOi...` | API Key lấy từ 5sim.net |
   | `FIVESIM_COUNTRY` | `usa` | Cố định US |
   | `FIVESIM_OPERATOR` | `any` | Cố định any |
   | `FIVESIM_PRODUCT` | `roblox` | Cố định roblox |
   | `CARD_PARTNER_ID` | `your_card_partner_id` | Partner ID từ nhà cung cấp thẻ |
   | `CARD_PARTNER_KEY` | `your_card_partner_key` | Partner Key từ nhà cung cấp thẻ |
   | `CARD_API_BASE` | `https://thesieure.com` | Hoặc URL API nạp thẻ |
   | `CARD_CALLBACK_URL` | `https://troblox-otp.onrender.com/api/card/callback/` | URL nhận callback thẻ |
   | `FERNET_KEY` | *(Chạy lệnh `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` để tạo)* | Mã hóa mã thẻ cào |

6. Bấm nút **Create Web Service** (hoặc **Deploy**).
   Render sẽ tự động cài thư viện, gom static file, chạy migrate database lên Supabase và khởi chạy Gunicorn.

7. Sau khi trang báo **Live**:
   - Vào tab **Shell** trên Render Dashboard để tạo tài khoản Admin đầu tiên:
     ```bash
     python manage.py createsuperuser
     ```
     Nhập username, email (tùy chọn) và mật khẩu admin.
   - Bây giờ bạn có thể đăng nhập vào web theo domain Render: `https://<ten-service>.onrender.com`.

---

### Cách 2: Deploy tự động bằng file `render.yaml` (Blueprint)

Nếu bạn chọn **New +** -> **Blueprint**:
Render sẽ tự đọc file [render.yaml](render.yaml) đã có sẵn trong repo:
- **Build Command** tự động điền: `pip install -r requirements.txt && python manage.py collectstatic --noinput && python manage.py migrate`
- **Start Command** tự động điền: `gunicorn config.wsgi:application --workers 2 --threads 4 --timeout 60`
- **Health Check Path** tự động điền: `/healthz`
- Bạn chỉ cần điền các giá trị secret (`DATABASE_URL`, `FIVESIM_API_KEY`,...) vào bảng biến môi trường rồi bấm **Apply**.

---

## 8. Cấu hình Cron Job cho `/internal/tick/`

Vì gói Render Free không có background worker chạy liên tục, hệ thống dùng endpoint `/internal/tick/` để:
- Kiểm tra lại các thẻ cào đang `PENDING` quá 1 phút (và đánh dấu hết hạn sau 30 phút).
- Tự động hủy & hoàn tiền các đơn thuê số `PENDING` đã quá hạn (`expires_at`).

Thiết lập trên **cron-job.org** hoặc **UptimeRobot** (khuyến nghị mỗi **1 phút**):
- **URL**: `https://<domain-cua-ban>/internal/tick/?token=<TICK_TOKEN>`
  (Hoặc gửi header `X-Tick-Token: <TICK_TOKEN>`).
- **Method**: `GET` hoặc `POST`.
- **Chu kỳ**: `Every 1 minute`.
- Kết quả trả về JSON `{"ok": true, "results": {...}}`. Endpoint có cơ chế khóa (`pg_try_advisory_lock` trên PostgreSQL) nên an toàn nếu nhiều request trùng nhau.
