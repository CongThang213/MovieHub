# MovieHub API

Backend đặt vé xem phim viết bằng **Python / FastAPI**, theo kiến trúc nhiều tầng
(domain → application → infrastructure → interface). Dự án tập trung vào phần khó nhất của
hệ thống đặt vé: **không để hai người đặt trùng một ghế**, kể cả khi họ bấm cùng lúc.

> **Trạng thái:** chỉ có backend (chưa có giao diện). Đây là dự án học tập/portfolio, chưa
> chạy production. Xem mục [Giới hạn đã biết](#giới-hạn-đã-biết) trước khi đánh giá.

## Điểm chính

- **105 endpoint HTTP** (+1 WebSocket), 26 bảng, 109 use case.
  Phim, thể loại, rạp, phòng chiếu + sơ đồ ghế, lịch chiếu, voucher, đánh giá, banner,
  đặt vé, thanh toán (VNPay), giữ ghế tạm thời qua Redis.
- **Chống đặt trùng ghế ở tầng database**: unique index một phần
  `(showtime_id, seat_id) WHERE active` trên `booking_seats`. Người thua nhận `409`.
- **Giữ ghế có thời hạn**: booking chưa thanh toán giữ ghế `BOOKING_HOLD_MINUTES` phút
  (mặc định 15), sau đó tự hết hạn (kiểm tra khi đặt vé + job nền mỗi 60 giây).
- **Xác thực + phân quyền (RBAC) mặc định từ chối**; booking/payment chỉ chủ sở hữu hoặc admin xem được.
- **48 test tự động** (pytest) chạy trên database test riêng, có test mô phỏng 20 người
  đặt cùng một ghế. CI bằng GitHub Actions (ruff + pytest).

## Chạy thử nhanh (Docker)

Yêu cầu: Docker + Docker Compose.

```bash
docker compose up --build                      # API + PostgreSQL 16 + Redis 7, tự chạy migration
docker compose exec api python -m scripts.seed # dữ liệu mẫu: 3 phim, 1 phòng 24 ghế, 9 suất chiếu
# Swagger UI: http://localhost:8000/docs   (đổi cổng: API_PORT=8010 docker compose up --build)
```

Compose bật **auth giả lập** (xem bên dưới) nên chạy được mà không cần Firebase. Token demo:

```bash
ADMIN="Authorization: Bearer fake:demo-admin:admin@example.com:admin"
USER="Authorization: Bearer fake:demo-user-1:user1@example.com:customer"

curl localhost:8000/films/                                   # công khai
curl -H "$USER" localhost:8000/halls/hall-1/layout           # sơ đồ ghế
curl -X POST -H "$USER" -H 'content-type: application/json' \
  -d '{"showtime_id":"show-1","booking_seat_ids":["seat-1-A1"]}' localhost:8000/bookings/   # 201
# người thứ hai đặt cùng ghế -> 409 SEAT_ALREADY_RESERVED
```

Trong Swagger UI bấm **Authorize** và dán `fake:demo-admin:admin@example.com:admin`.

## Xác thực: Firebase thật chưa được kiểm chứng

- Mã sản xuất dùng **Firebase Authentication** (ID token). **Tôi chưa chạy luồng Firebase thật
  trong repo này** (không có project/credential trong repo), nên đăng ký, đăng nhập và đặt
  lại mật khẩu qua Firebase **chưa được kiểm chứng**. Cloudinary (upload ảnh), MailerSend (email)
  và callback VNPay IPN/return cũng chưa được kiểm chứng với khóa thật.
- Để demo và test, có **auth giả lập** bật bằng `FAKE_AUTH_ENABLED=true`
  (token dạng `fake:<uid>:<email>:<role>`, không kiểm tra gì cả).
  - Mặc định **TẮT**.
  - Ứng dụng **từ chối khởi động** nếu `ENVIRONMENT=production` mà giả lập đang bật
    (có test: `tests/test_auth_and_rbac.py`).
  - `docker-compose.yml` bật nó có chủ đích, chỉ để chạy demo cục bộ.

## Cấu hình

Sao chép `.env.example` thành `.env` và điền giá trị thật (không commit `.env`).
Các biến quan trọng: `ENVIRONMENT`, `FAKE_AUTH_ENABLED`, `DATABASE_URL`, `DATABASE_URL_ASYNC`,
`REDIS_URL`, `FIREBASE_CREDENTIALS`, `BOOKING_HOLD_MINUTES`, và nhóm `CLOUDINARY_*`, `MAILERSEND_*`, `VNPAY_*`.

Chạy không Docker: `pip install -r requirements.txt`, `alembic upgrade head`,
`uvicorn src.main:app --reload`.

## Kiến trúc

```mermaid
flowchart LR
  C[Client] --> MW[AuthMiddleware<br/>xác thực + RBAC]
  MW --> R[interface: routes / schemas]
  R --> UC[application: use cases]
  UC --> D[domain: models, repository interfaces]
  UC --> INF[infrastructure]
  INF --> PG[(PostgreSQL)]
  INF --> RD[(Redis)]
  INF --> EXT[Firebase / Cloudinary / MailerSend / VNPay]
```

| Tầng | Vai trò |
|---|---|
| `src/domain` | model, enum, exception, interface repository (không phụ thuộc framework) |
| `src/application` | 109 use case, DTO, service interface |
| `src/infrastructure` | SQLAlchemy entity + repository, Redis, Firebase, VNPay, Cloudinary, MailerSend |
| `src/interface` | FastAPI routes, schema, middleware xác thực/RBAC |
| `migrations/` | Alembic (6 migration) |

Dependency injection bằng `dependency-injector`.

## Luồng đặt vé

```mermaid
sequenceDiagram
  participant U as Người dùng
  participant API
  participant DB as PostgreSQL
  U->>API: POST /bookings/ (showtime, ghế)
  API->>DB: huỷ các giữ chỗ hết hạn của suất chiếu
  API->>DB: kiểm tra ghế thuộc phòng của suất chiếu; ghế đã bị giữ?
  API->>DB: INSERT booking + booking_seats (active=true)
  alt có người khác vừa giữ ghế đó
    DB-->>API: vi phạm unique index
    API-->>U: 409 SEAT_ALREADY_RESERVED
  else thành công
    API-->>U: 201 (status=created, giữ ghế 15 phút)
  end
  U->>API: POST /payment/bookings/{id}/payments
  API-->>U: payment_url (VNPay, đã ký)
  Note over API,DB: quá hạn mà chưa trả tiền: booking -> cancelled, active=false, ghế được nhả
```

Cơ sở dữ liệu là **nguồn sự thật** cho việc chống trùng ghế. Lớp Redis
(`/seat-booking/*`, `SET NX EX` + WebSocket) là giữ chỗ tạm thời để cập nhật sơ đồ ghế
theo thời gian thực; `POST /bookings/` **không** phụ thuộc vào nó.

## Chạy test

```bash
docker compose -f docker-compose.test.yml up -d --wait   # Postgres + Redis riêng cho test
pip install -r requirements-dev.txt
pytest -q
ruff check .
```

- Test dùng database `moviehub_test`; `tests/conftest.py` **từ chối chạy** nếu tên database
  không kết thúc bằng `_test`, nên không thể đụng vào database dev.
- Schema được tạo bằng chính các migration Alembic; dữ liệu được nạp lại trước mỗi test.

### Kết quả đo được

| Kiểm tra | Kết quả |
|---|---|
| `pytest -q` | 48 test pass (~16 giây, máy phát triển Windows 11) |
| 20 request đồng thời đặt cùng 1 ghế (3 ghế khác nhau) | mỗi lần đúng **1 × 201 và 19 × 409**; DB có đúng 1 dòng active |
| Cùng thí nghiệm khi bỏ unique index (đối chứng) | **15** và **9** (trên 20) request cùng thành công cho 1 ghế |
| Code gốc (trước khi sửa), 20 request đồng thời | **2** request cùng thành công cho 1 ghế |
| Redis `SET NX` giữ ghế, 20 người đồng thời | đúng 1 người giữ được; sau TTL người khác giữ được |

Các con số đo trên máy cục bộ với dữ liệu mẫu nhỏ; chúng chứng minh tính đúng đắn, **không phải benchmark hiệu năng**.
Workflow CI đã được viết nhưng **chưa được chạy trên GitHub** (chưa push).

## Endpoint (105)

Banners 5 · Booking 6 · Cinemas 6 · Film Formats 5 · Film Promotions 5 · Film Reviews 6 · Films 4 ·
Genres 6 · Halls 9 · Images 1 · Payment 4 · Payment Methods 6 · Seat Booking 7 · Seat Categories 5 ·
Services 5 · Showtimes 9 · Users 4 · Vouchers 7 · Authentication 2 · WebSocket (HTTP) 2 · root 1.
Tài liệu đầy đủ ở `/docs` (Swagger) và `/redoc`.

## Phân quyền

Mặc định từ chối: đường dẫn chưa khai báo trong `rbac_config.py` chỉ admin được dùng.
Khách (customer) chỉ đọc danh mục, đặt vé, thanh toán, đánh giá; không tạo được voucher,
phòng, thể loại... `GET /bookings/` (toàn bộ) chỉ admin; xem booking/payment chỉ chủ sở hữu hoặc admin.

## Ưu điểm

- Chống đặt trùng ghế được đảm bảo bởi database, có test đồng thời và đối chứng.
- Tách tầng rõ ràng, dễ thay thế hạ tầng (repository interface, DI).
- Chạy lại được từ đầu: Docker Compose, migration, seed, test, CI.

## Giới hạn đã biết

- **Firebase, Cloudinary, MailerSend, VNPay IPN/return chưa kiểm chứng** với dịch vụ thật.
  Chỉ có test cho việc tạo thanh toán và `payment_url` đã ký (chưa gọi sandbox VNPay).
- Booking hết hạn sau 15 phút kể cả khi người dùng đang ở giữa bước thanh toán
  (chưa có xử lý "đang thanh toán").
- Chưa có test cho: sửa/xóa đánh giá của người khác, upload ảnh, WebSocket, IPN, voucher.
  Quyền sở hữu của đánh giá chưa được kiểm chứng.
- Enum Python `AccountType` có `STAFF` nhưng enum trong database chỉ có `ADMIN`/`CUSTOMER`;
  vai trò lạ bị coi là customer. Bảng `cities` chưa có API (chỉ seed bằng SQL).
- Router/use case `film_cast` và `film_trailer` có mã nhưng chưa có route; `PATCH/DELETE /films/{id}` chưa có.
- Chưa có rate limit, cache lịch chiếu, hay đo hiệu năng.
- Khóa Firebase cũ nằm trong lịch sử git của repo gốc; chủ repo cần tự xoay khóa và đổi mật khẩu admin.
- Windows: dùng `127.0.0.1` thay vì `localhost` cho Postgres khi chạy ngoài Docker
  (IPv6 làm kết nối treo); `tests/conftest.py` đã xử lý event loop cho Windows.
