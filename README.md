# MovieHub API

Backend đặt vé xem phim viết bằng **Python / FastAPI**: quản lý phim, rạp, phòng chiếu, suất chiếu;
đặt vé có giữ ghế; thanh toán qua VNPay; xác thực JWT. Trọng tâm kỹ thuật là những chỗ khó của một hệ thống đặt vé:
**không bán trùng ghế, không xếp trùng suất chiếu, xử lý thanh toán an toàn khi bị gọi lặp**, và **xác thực/phân quyền chặt chẽ**.

> Phạm vi: chỉ có backend (REST API + WebSocket), chưa có giao diện. Chưa triển khai production.
> Các giới hạn đã biết nằm ở cuối tài liệu.

## Mục lục
1. [Tổng quan](#1-tổng-quan)
2. [Công nghệ](#2-công-nghệ)
3. [Chạy thử nhanh](#3-chạy-thử-nhanh-docker)
4. [Kiến trúc](#4-kiến-trúc)
5. [Luồng đặt vé và thanh toán](#5-luồng-đặt-vé-và-thanh-toán)
6. [Tính đúng đắn dữ liệu](#6-tính-đúng-đắn-dữ-liệu)
7. [Xác thực và phân quyền](#7-xác-thực-và-phân-quyền)
8. [Cơ sở dữ liệu](#8-cơ-sở-dữ-liệu)
9. [Danh sách endpoint](#9-danh-sách-endpoint)
10. [Cấu hình](#10-cấu-hình)
11. [Kiểm thử và CI](#11-kiểm-thử-và-ci)
12. [Cấu trúc thư mục](#12-cấu-trúc-thư-mục)
13. [Giới hạn đã biết](#13-giới-hạn-đã-biết)

---

## 1. Tổng quan

### Hệ thống làm gì
MovieHub là API cho một hệ thống rạp chiếu phim với hai nhóm người dùng:

- **Khách hàng (customer):** xem phim, lịch chiếu, sơ đồ ghế; đặt vé; thanh toán; đánh giá phim.
- **Quản trị viên (admin):** quản lý toàn bộ danh mục (phim, thể loại, rạp, phòng, ghế, suất chiếu, voucher, banner, dịch vụ đi kèm,
  phương thức thanh toán) và xem mọi đặt vé.

### Các nhóm chức năng
| Nhóm | Nội dung |
|---|---|
| Danh mục phim | Phim, thể loại, định dạng chiếu (2D/3D…), khuyến mãi phim, đánh giá, banner |
| Rạp và phòng chiếu | Thành phố, rạp, phòng; sơ đồ ghế gồm hàng, ghế, hạng ghế (giá gốc theo hạng) |
| Suất chiếu | Phòng + phim + định dạng + giờ bắt đầu/kết thúc; tìm theo phim, phòng, rạp, khoảng ngày |
| Đặt vé | Chọn nhiều ghế trong một suất; giá tính ở server theo hạng ghế; voucher; dịch vụ đi kèm |
| Giữ ghế tạm thời | Ghế được giữ có thời hạn cho tới khi thanh toán; hết hạn thì tự nhả |
| Thanh toán | Tạo giao dịch VNPay (URL có chữ ký HMAC-SHA512), nhận IPN, xử lý idempotent, mã vé cho từng ghế |
| Thời gian thực | WebSocket cập nhật trạng thái ghế theo suất chiếu; Redis giữ chỗ tạm thời |
| Tài khoản | Đăng ký, đăng nhập, làm mới token, đăng xuất, thông tin cá nhân |

### Những điểm nổi bật về kỹ thuật
- **Chống đặt trùng ghế ở tầng database** bằng unique index một phần trên `booking_seats` (đo được: 20 request đồng thời
  vào cùng một ghế luôn cho đúng 1×201 và 19×409).
- **Chống xếp trùng suất chiếu** trong cùng một phòng bằng exclusion constraint của PostgreSQL.
- **IPN VNPay idempotent:** nhận trùng hoặc đồng thời một thông báo chỉ xử lý một lần.
- **Xác thực JWT tự viết:** access token ngắn hạn, refresh token xoay vòng có phát hiện dùng lại, blacklist Redis, bcrypt,
  rate limit theo IP, vai trò luôn đọc từ database.
- **Phân quyền mặc định từ chối** (đường dẫn chưa khai báo chỉ admin được dùng), kiểm tra quyền sở hữu với booking, thanh toán, đánh giá.
- **Kiến trúc nhiều tầng** (domain / application / infrastructure / interface) với dependency injection.
- **Có thể chạy lại từ đầu:** Docker Compose, migration Alembic, seed, 149 test tự động, CI.

### Quy mô
108 endpoint HTTP (+1 WebSocket), 26 bảng, 111 use case, 11 migration, 149 test.

---

## 2. Công nghệ

| Lớp | Công nghệ |
|---|---|
| Ngôn ngữ / framework | Python 3.11, FastAPI 0.168, Pydantic 2 |
| Cơ sở dữ liệu | PostgreSQL 16, SQLAlchemy 2.1 (async), driver psycopg 3, Alembic |
| Bộ nhớ đệm / realtime | Redis 7 (`redis.asyncio`): blacklist token, rate limit, giữ ghế tạm thời |
| Bảo mật | PyJWT (HS256), bcrypt |
| DI / tác vụ nền | dependency-injector, APScheduler (quét giữ ghế hết hạn) |
| Dịch vụ ngoài | VNPay (thanh toán), Cloudinary (ảnh), MailerSend (email) |
| Hạ tầng | Docker, Docker Compose, GitHub Actions |
| Chất lượng | pytest + pytest-asyncio, httpx, ruff |

---

## 3. Chạy thử nhanh (Docker)

Yêu cầu: Docker + Docker Compose.

```bash
docker compose up --build -d                    # API + PostgreSQL 16 + Redis 7, tự chạy migration
docker compose exec api python -m scripts.seed  # dữ liệu mẫu + 3 tài khoản demo
# Swagger UI: http://127.0.0.1:8000/docs
# Đổi cổng nếu 8000 bận:  API_PORT=8010 docker compose up --build -d
```

Trên Windows nên dùng `127.0.0.1` thay cho `localhost` (IPv6 có thể làm kết nối treo).

**Dữ liệu mẫu:** 3 phim, 1 phòng 24 ghế (`hall-1`, ghế dạng `seat-1-A1`), 9 suất chiếu (`show-1`…`show-9`), 3 tài khoản:

| Email | Vai trò | Mật khẩu (chỉ dùng cho dev, nằm trong `scripts/seed.py`) |
|---|---|---|
| `admin@example.com` | admin | `Dev-Admin#2026` |
| `user1@example.com`, `user2@example.com` | customer | `Dev-User#2026` |

### Thử luồng chính trong Swagger
1. `POST /auth/login` với `user1@example.com` → copy `access_token`.
2. Bấm **Authorize** (góc trên bên phải), dán token, xác nhận.
3. `GET /halls/hall-1/layout` → sơ đồ ghế.
4. `POST /bookings/` với `{"showtime_id": "show-1", "booking_seat_ids": ["seat-1-A1"]}` → **201**.
5. Đăng nhập `user2@example.com`, đặt lại đúng ghế đó → **409** `SEAT_ALREADY_RESERVED`.
6. `POST /payment/bookings/{booking_id}/payments` (header `Idempotency-Key`, body `{"payment_method_id": "pm-vnpay"}`) → `payment_url` có chữ ký VNPay.

### Thử bằng curl
```bash
B=http://127.0.0.1:8000
TOKEN=$(curl -s -X POST $B/auth/login -H 'content-type: application/json' \
  -d '{"email":"user1@example.com","password":"Dev-User#2026"}' | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")
curl -H "Authorization: Bearer $TOKEN" $B/halls/hall-1/layout
curl -X POST -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d '{"showtime_id":"show-1","booking_seat_ids":["seat-1-A1"]}' $B/bookings/
```

### Chạy không dùng Docker
```bash
pip install -r requirements.txt
cp .env.example .env        # điền DATABASE_URL, REDIS_URL, ...
alembic upgrade head
python -m scripts.seed
uvicorn src.main:app --reload
```

---

## 4. Kiến trúc

```mermaid
flowchart LR
  C[Client] --> MW[AuthMiddleware<br/>JWT + RBAC]
  MW --> R[interface: routes / schemas]
  R --> UC[application: use cases]
  UC --> D[domain: models, repository interfaces]
  UC --> INF[infrastructure]
  INF --> PG[(PostgreSQL)]
  INF --> RD[(Redis)]
  INF --> EXT[VNPay / Cloudinary / MailerSend]
```

| Tầng | Vai trò |
|---|---|
| `src/domain` | Model, enum, exception, interface repository/gateway. Không phụ thuộc framework |
| `src/application` | 111 use case (mỗi use case một hành động), DTO, service ứng dụng |
| `src/infrastructure` | Entity SQLAlchemy, repository, Redis, bảo mật (JWT, bcrypt, rate limit), cổng VNPay, Cloudinary, MailerSend |
| `src/interface` | Route FastAPI, schema request/response, middleware xác thực + RBAC, handler lỗi |
| `migrations/` | Alembic (11 migration) |

Mỗi request đi qua `AuthMiddleware` trước khi tới route: xác thực token, nạp người dùng từ database, kiểm tra quyền theo
đường dẫn + phương thức. Lỗi nghiệp vụ là các `AppException` có mã lỗi ổn định (ví dụ `SEAT_ALREADY_RESERVED`),
được chuyển thành JSON thống nhất; vi phạm ràng buộc database không lường trước được chuyển thành 4xx (không lộ SQL).

Dependency injection bằng `dependency-injector`: repository, use case, dịch vụ bảo mật được khai báo trong các container,
nên thay thế hạ tầng (ví dụ cổng thanh toán) không phải sửa use case.

---

## 5. Luồng đặt vé và thanh toán

```mermaid
sequenceDiagram
  participant U as Khách hàng
  participant API
  participant DB as PostgreSQL
  participant V as VNPay
  U->>API: POST /bookings/ (suất chiếu, danh sách ghế)
  API->>DB: huỷ các giữ chỗ hết hạn của suất chiếu
  API->>DB: ghế thuộc phòng của suất chiếu? ghế đã bị giữ?
  API->>DB: INSERT booking + booking_seats (active=true)
  alt có người khác vừa giữ ghế đó
    DB-->>API: vi phạm unique index
    API-->>U: 409 SEAT_ALREADY_RESERVED
  else thành công
    API-->>U: 201 (status=created, giữ ghế 15 phút)
  end
  U->>API: POST /payment/bookings/{id}/payments
  API-->>U: payment_url (VNPay, đã ký)
  U->>V: thanh toán trên trang VNPay
  V->>API: GET /payment/IPN (server-to-server, có chữ ký)
  API->>DB: xác thực chữ ký + số tiền, khoá giao dịch, booking=paid, sinh mã vé
  API-->>V: RspCode 00
```

**Trạng thái booking:** `created` → `paid` (sau IPN thành công) hoặc `cancelled` (hết hạn, thất bại, huỷ). Ghế của booking `cancelled` được nhả.

**Giữ ghế có thời hạn**
- Booking chưa thanh toán giữ ghế `BOOKING_HOLD_MINUTES` phút (mặc định 15).
- Hết hạn khi có người đặt cùng suất chiếu (kiểm tra tức thời) và bằng job nền chạy mỗi 60 giây.
- Nếu khách đã bắt đầu thanh toán, ghế được giữ thêm `BOOKING_PAYMENT_GRACE_MINUTES` phút (mặc định 15), tối đa `hold + grace`
  kể từ lúc đặt, nên bấm tạo thanh toán liên tục không giữ ghế mãi mãi.

**IPN VNPay**
- Kiểm tra chữ ký HMAC-SHA512 (so sánh thời gian hằng) và số tiền; mã tham chiếu `vnp_TxnRef` là mã thanh toán dạng 32 ký tự hex
  (VNPay giới hạn 34 ký tự).
- Giao dịch được khoá (`SELECT … FOR UPDATE`) khi xử lý: IPN gửi trùng hoặc đồng thời chỉ được xử lý một lần (lần sau trả `02`).
- Thanh toán thất bại: booking bị huỷ và ghế được nhả.
- Thanh toán thành công **sau khi** booking đã hết hạn: không khôi phục booking (ghế có thể đã thuộc người khác); giao dịch được đánh dấu
  `needs_refund` trong metadata.

**Redis giữ chỗ tạm thời (`/seat-booking`, WebSocket)** là lớp cập nhật thời gian thực cho sơ đồ ghế (`SET NX EX`); **database là nguồn sự thật**,
`POST /bookings/` không phụ thuộc vào Redis.

---

## 6. Tính đúng đắn dữ liệu

| Vấn đề | Cách giải quyết | Kiểm chứng |
|---|---|---|
| Hai người đặt cùng một ghế cùng lúc | `UNIQUE (showtime_id, seat_id) WHERE active` trên `booking_seats`; booking hết hạn/huỷ đặt `active=false` để nhả ghế mà vẫn giữ lịch sử | 20 request đồng thời → luôn 1×201 + 19×409 |
| Hai suất chiếu chồng giờ trong một phòng | `EXCLUDE USING gist (hall_id WITH =, tsrange(start_time, end_time) WITH &&)` (khoảng nửa mở: suất sau được bắt đầu đúng lúc suất trước kết thúc) | 10 request đồng thời → luôn 1×201 + 9×409 |
| IPN nhận lặp / đồng thời | Khoá hàng thanh toán, chỉ trạng thái `pending` mới được xử lý | 10 IPN đồng thời → 1×`00` + 9×`02` |
| Email trùng khi đăng ký đồng thời | Unique index trên `lower(email)`, `IntegrityError` → 409 | 1×201 cho các request đồng thời cùng email |
| Giữ ghế vô hạn | Hạn giữ cứng `hold + grace` | Test dịch thời gian tạo booking |

Vì sao unique "một phần": một ghế của một suất có thể xuất hiện nhiều lần trong `booking_seats` theo thời gian (người A giữ rồi hết hạn,
người B đặt lại). Unique thường sẽ chặn B mãi mãi; unique chỉ tính các dòng `active` thì vừa chặn đặt trùng vừa cho nhả ghế.
Chi tiết ở [docs/DATABASE.md](docs/DATABASE.md).

---

## 7. Xác thực và phân quyền

Chi tiết (sơ đồ, lý do thiết kế): [docs/AUTH.md](docs/AUTH.md).

- **Mật khẩu:** bcrypt (12 vòng), tối thiểu 8 ký tự, tối đa 72 byte; băm chạy ngoài event loop; email lạ vẫn tốn thời gian băm và trả
  cùng thông báo như sai mật khẩu (không dò được email).
- **Access token** (JWT HS256, 15 phút) và **refresh token** (7 ngày). Refresh **xoay vòng**: mỗi lần dùng cấp cặp mới và đánh dấu token cũ đã dùng;
  nếu token cũ bị dùng lại, cả phiên bị thu hồi.
- **Đăng xuất** đưa access token vào blacklist Redis (TTL = thời gian còn lại) và thu hồi phiên.
- **Vai trò không nằm trong token:** mỗi request đọc `account_type` và `is_active` từ database nên đổi quyền hoặc khoá tài khoản có hiệu lực ngay.
- **Rate limit** theo IP (Redis): đăng ký 5/giờ, đăng nhập 5/phút, refresh 10/phút → `429` kèm `Retry-After`. Đăng nhập sai nhiều lần theo email
  chỉ làm chậm, không khoá tài khoản. `X-Forwarded-For` chỉ được tin khi kết nối đến từ `TRUSTED_PROXIES`.
- **Redis lỗi → từ chối** (fail closed) thay vì bỏ qua kiểm tra thu hồi.
- **WebSocket** xác thực bằng tin nhắn đầu tiên `{"action":"auth","token":"…"}` (token không nằm trong URL nên không lọt vào log).
- **Production:** `JWT_SECRET` thiếu, mặc định hoặc ngắn hơn 32 ký tự thì ứng dụng không khởi động; seed từ chối mật khẩu dev ở production.
- **RBAC:** hai vai trò `ADMIN`, `CUSTOMER`. Đường dẫn chưa khai báo trong `rbac_config.py` chỉ admin được dùng. Booking, thanh toán, đánh giá
  kiểm tra chủ sở hữu (admin xem được tất cả; chỉ chủ mới sửa đánh giá).
- **Swagger:** mọi endpoint không công khai khai báo yêu cầu Bearer trong OpenAPI, nên nút **Authorize** hoạt động cho toàn bộ API.

---

## 8. Cơ sở dữ liệu

26 bảng PostgreSQL, quan hệ và ràng buộc được mô tả trong [docs/DATABASE.md](docs/DATABASE.md) (sơ đồ ER, ghi chú từng bảng,
các ràng buộc quan trọng của `booking_seats`, `showtimes`, `payments`, `users`).

Một số ràng buộc quan trọng: unique một phần cho ghế đang giữ, exclusion constraint cho suất chiếu, unique `lower(email)` cho người dùng,
unique tên phim, mã voucher và định dạng chiếu. `users.id` là UUID do server sinh.

Schema được quản lý bằng Alembic (`alembic upgrade head`). Có test nâng cấp từ database mới và từ database schema cũ có dữ liệu.

---

## 9. Danh sách endpoint

108 endpoint HTTP, tài liệu tương tác tại `/docs` (Swagger) và `/redoc`.

| Nhóm | Số endpoint | Nhóm | Số endpoint |
|---|---|---|---|
| Authentication | 5 | Seat Booking (Redis) | 7 |
| Banners | 5 | Seat Categories | 5 |
| Booking | 6 | Services | 5 |
| Cinemas | 6 | Showtimes | 9 |
| Film Formats | 5 | Users | 4 |
| Film Promotions | 5 | Vouchers | 7 |
| Film Reviews | 6 | WebSocket (HTTP) | 2 |
| Films | 4 | Payment | 4 |
| Genres | 6 | Payment Methods | 6 |
| Halls | 9 | Images | 1 |
| root | 1 | | |

Authentication: `POST /auth/register`, `/auth/login`, `/auth/refresh`, `/auth/logout`, `GET /auth/me`.
Ngoài ra có 1 endpoint WebSocket `/ws/seat-booking/{showtime_id}`.

---

## 10. Cấu hình

Sao chép `.env.example` thành `.env` và điền giá trị thật (không commit `.env`).

| Biến | Ý nghĩa |
|---|---|
| `ENVIRONMENT` | `development` / `test` / `production` |
| `JWT_SECRET` | Bắt buộc ở production, ≥ 32 ký tự (`python -c "import secrets; print(secrets.token_urlsafe(48))"`) |
| `ACCESS_TOKEN_MINUTES`, `REFRESH_TOKEN_DAYS` | Thời hạn token (mặc định 15 phút / 7 ngày) |
| `TRUSTED_PROXIES` | Danh sách IP/CIDR của reverse proxy được tin `X-Forwarded-For` (mặc định rỗng) |
| `SEED_ADMIN_PASSWORD`, `SEED_USER_PASSWORD` | Mật khẩu cho `scripts/seed.py`, bắt buộc ở production |
| `DATABASE_URL`, `DATABASE_URL_ASYNC`, `REDIS_URL` | Kết nối PostgreSQL / Redis |
| `BOOKING_HOLD_MINUTES`, `BOOKING_PAYMENT_GRACE_MINUTES` | Thời gian giữ ghế / gia hạn khi đang thanh toán (mặc định 15 / 15) |
| `BOOKING_EXPIRY_SWEEP_SECONDS` | Chu kỳ job nền quét giữ ghế hết hạn (mặc định 60) |
| `REGISTER_LIMIT`, `LOGIN_LIMIT`, `REFRESH_LIMIT` | Giới hạn tốc độ |
| `VNPAY_*` | Cấu hình VNPay (mã đơn vị, khoá băm, URL thanh toán, URL trả về) |
| `CLOUDINARY_*`, `MAILERSEND_*` | Dịch vụ ảnh / email |

---

## 11. Kiểm thử và CI

```bash
docker compose -f docker-compose.test.yml up -d --wait   # Postgres + Redis riêng cho test
pip install -r requirements-dev.txt
pytest -q
ruff check .
```

- Test chạy trên database `moviehub_test` riêng; `tests/conftest.py` **từ chối chạy** nếu tên database không kết thúc bằng `_test`.
- Schema tạo bằng chính các migration Alembic; dữ liệu mẫu được nạp lại trước mỗi test; đăng nhập bằng tài khoản seed qua `/auth/login` thật.
- **149 test**, nhóm chính:

| File | Nội dung |
|---|---|
| `test_concurrency.py` | 20 request đồng thời vào một ghế; Redis giữ chỗ |
| `test_booking_flow.py` | Đặt vé, giá, hết hạn giữ ghế, quét nền |
| `test_payment.py`, `test_payment_ipn.py` | Tạo thanh toán, IPN (chữ ký, số tiền, trùng, đồng thời, thất bại, trả tiền sau hết hạn), giữ ghế khi đang thanh toán |
| `test_auth_core.py`, `test_auth_flows.py` | Băm mật khẩu, token, rate limit; đăng ký/đăng nhập/refresh/đăng xuất, tái sử dụng refresh, WebSocket, khởi động production |
| `test_auth_and_rbac.py` | RBAC mặc định từ chối, quyền sở hữu, OpenAPI khai báo Bearer |
| `test_showtime_overlap.py` | Chống chồng suất chiếu, kể cả đồng thời |
| `test_reviews.py`, `test_integrity_errors.py` | Quyền sở hữu đánh giá; lỗi ràng buộc DB thành 4xx |
| `test_migrations.py` | Migration trên database mới và trên schema cũ có dữ liệu |

### Số liệu đo được (máy phát triển Windows 11, dữ liệu mẫu nhỏ)
| Kiểm tra | Kết quả |
|---|---|
| `pytest -q` | 149 test pass (~60 giây) |
| 20 request đồng thời đặt 1 ghế (3 ghế khác nhau) | mỗi lần đúng **1×201 và 19×409**; database có đúng 1 dòng active |
| Cùng thí nghiệm khi bỏ unique index (đối chứng) | **15** và **9** (trên 20) request cùng thành công |
| 10 request đồng thời tạo suất chiếu chồng giờ | có constraint: 6/6 lần đúng 1 suất; chỉ check ở tầng ứng dụng: 3/5 lần ra nhiều hơn 1 |
| Redis `SET NX` giữ ghế, 20 người đồng thời | đúng 1 người giữ được; sau TTL người khác giữ được |

Các con số chứng minh tính đúng đắn, **không phải benchmark hiệu năng**.

**CI** (GitHub Actions, `.github/workflows/ci.yml`): job `lint` (ruff) và job `test` (Postgres 16 + Redis 7 làm service, chạy pytest).

---

## 12. Cấu trúc thư mục

```
config/            cấu hình (pydantic-settings): app, DB, Redis, auth, booking, VNPay, ...
docs/              AUTH.md, DATABASE.md
migrations/        Alembic (versions/)
scripts/seed.py    dữ liệu mẫu + tài khoản demo
src/
  domain/          model, enum, exception, interface repository/gateway
  application/     use cases, DTO, services
  infrastructure/  database (entity, mapper), repositories, security, gateway (VNPay), services (Redis, ...)
  interface/       endpoints (routes, schemas, middleware), utilities
  main.py          khởi tạo FastAPI, middleware, router, OpenAPI
tests/             pytest (149 test)
Dockerfile, docker-compose.yml, docker-compose.test.yml
```

---

## 13. Giới hạn đã biết

- **Dịch vụ ngoài chưa kiểm chứng với tài khoản thật:** VNPay (IPN được test bằng request tự ký theo thuật toán của VNPay, không phải
  cuộc gọi từ sandbox), Cloudinary (upload ảnh), MailerSend (email).
- **Chưa có hoàn tiền:** thanh toán thành công sau khi booking hết hạn chỉ được đánh dấu `needs_refund`.
- **Xác thực:** không có đặt lại mật khẩu, xác minh email, 2FA. Token được kiểm tra khi kết nối WebSocket nhưng kết nối đang mở
  không bị ngắt khi token hết hạn. Đổi `JWT_SECRET` làm mọi token đang lưu hành mất hiệu lực.
- **Rate limit** chỉ áp cho `/auth/register`, `/auth/login`, `/auth/refresh`.
- **Chưa có test** cho upload ảnh và voucher. Chưa có cache lịch chiếu và chưa đo hiệu năng/tải.
- **Chưa có API** cho bảng `cities` (chỉ seed bằng SQL), `film_cast`/`film_trailer` có use case nhưng chưa có route;
  chưa có `PATCH`/`DELETE /films/{id}`.
- **Schema:** còn 68 chỗ khai báo model khác schema thật (index/nullable chỉ khác về khai báo, không ảnh hưởng hành vi), xem
  [docs/DATABASE.md](docs/DATABASE.md). `alembic check` vì vậy chưa sạch và chưa đưa vào CI.
- Một test từng thất bại đúng một lần khi máy phát triển đang bị treo (`test_forwarded_header_is_ignored_unless_proxy_is_trusted`), không tái hiện lại được.
