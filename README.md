# MovieHub API

Backend đặt vé xem phim viết bằng **Python / FastAPI**, theo kiến trúc nhiều tầng
(domain → application → infrastructure → interface).

> **Nguồn gốc dự án (nói thật):** đây là codebase tôi viết từ vài năm trước. Gần đây tôi đã
> **rà soát lại, sửa lỗi bảo mật và lỗi đặt trùng ghế, thay hệ thống xác thực bằng JWT tự viết,
> thêm Docker/test/CI/tài liệu**. Phần có chủ đích sửa được ghi rõ ở dưới; không phải mọi thứ
> đều được viết lại từ đầu.
>
> **Trạng thái:** chỉ có backend (chưa có giao diện), dự án học tập/portfolio, chưa chạy production.
> Xem [Giới hạn đã biết](#giới-hạn-đã-biết).

## Điểm chính

- **108 endpoint HTTP** (+1 WebSocket), 26 bảng, 111 use case, 11 migration.
- **Chống đặt trùng ghế ở tầng database**: unique index một phần
  `(showtime_id, seat_id) WHERE active` trên `booking_seats`; người thua nhận `409`.
  Giải thích: [docs/DATABASE.md](docs/DATABASE.md).
- **Giữ ghế có thời hạn**: booking chưa thanh toán giữ ghế `BOOKING_HOLD_MINUTES` phút (mặc định 15),
  hết hạn khi đặt vé + job nền mỗi 60 giây. Nếu khách đã bắt đầu thanh toán (payment `pending`), ghế được giữ thêm
  `BOOKING_PAYMENT_GRACE_MINUTES` phút (mặc định 15), tối đa `hold + grace` kể từ lúc đặt.
- **Suất chiếu không chồng giờ trong cùng phòng**, được đảm bảo bằng exclusion constraint của PostgreSQL (check ở tầng ứng dụng bị race).
- **IPN VNPay idempotent**: nhận trùng/đồng thời chỉ xử lý một lần; thanh toán thành công sau khi booking đã hết hạn
  được đánh dấu `needs_refund` (chưa có cơ chế hoàn tiền).
- **Xác thực JWT tự viết**: access 15 phút, refresh xoay vòng + phát hiện dùng lại, blacklist Redis,
  bcrypt, rate limit bằng Redis. Vai trò đọc từ DB mỗi request. Xem [docs/AUTH.md](docs/AUTH.md).
- **RBAC mặc định từ chối**; booking/payment chỉ chủ sở hữu hoặc admin xem được.
- **148 test tự động** (pytest, database test riêng), gồm 20 request đồng thời đặt một ghế và test migration
  (DB mới và DB schema cũ có dữ liệu). CI bằng GitHub Actions (ruff + pytest).

## Chạy thử nhanh (Docker)

Yêu cầu: Docker + Docker Compose.

```bash
docker compose up --build                      # API + PostgreSQL 16 + Redis 7, tự chạy migration
docker compose exec api python -m scripts.seed # dữ liệu mẫu + 3 tài khoản demo
# Swagger UI: http://localhost:8000/docs   (đổi cổng: API_PORT=8010 docker compose up --build)
```

Tài khoản demo (**chỉ để dev**, mật khẩu nằm trong `scripts/seed.py`): `admin@example.com`,
`user1@example.com`, `user2@example.com`. Seed từ chối chạy ở production nếu không đặt
`SEED_ADMIN_PASSWORD`/`SEED_USER_PASSWORD`.

```bash
# đăng nhập (dùng mật khẩu dev trong scripts/seed.py)
curl -X POST localhost:8000/auth/login -H 'content-type: application/json' \
  -d '{"email":"user1@example.com","password":"<mật khẩu dev>"}'
# -> {"access_token": "...", "refresh_token": "..."}
TOKEN=<access_token>
curl -H "Authorization: Bearer $TOKEN" localhost:8000/halls/hall-1/layout
curl -X POST -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d '{"showtime_id":"show-1","booking_seat_ids":["seat-1-A1"]}' localhost:8000/bookings/   # 201
# người thứ hai đặt cùng ghế -> 409 SEAT_ALREADY_RESERVED
```

Trong Swagger UI bấm **Authorize** và dán access token.

## Cấu hình

Sao chép `.env.example` thành `.env` và điền giá trị thật (không commit `.env`).
Quan trọng: `ENVIRONMENT`, `JWT_SECRET` (bắt buộc ≥32 ký tự ở production, nếu không app không khởi động),
`DATABASE_URL`, `DATABASE_URL_ASYNC`, `REDIS_URL`, `TRUSTED_PROXIES`, `BOOKING_HOLD_MINUTES`,
nhóm `CLOUDINARY_*`, `MAILERSEND_*`, `VNPAY_*`.
Chạy không Docker: `pip install -r requirements.txt`, `alembic upgrade head`, `uvicorn src.main:app --reload`.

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
  INF --> EXT[Cloudinary / MailerSend / VNPay]
```

| Tầng | Vai trò |
|---|---|
| `src/domain` | model, enum, exception, interface repository (không phụ thuộc framework) |
| `src/application` | 111 use case, DTO, service interface |
| `src/infrastructure` | SQLAlchemy entity + repository, Redis, bảo mật JWT, VNPay, Cloudinary, MailerSend |
| `src/interface` | FastAPI routes, schema, middleware xác thực/RBAC |
| `migrations/` | Alembic (11 migration) |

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
| `pytest -q` | 148 test pass (~60 giây, máy phát triển Windows 11) |
| 20 request đồng thời đặt cùng 1 ghế (3 ghế khác nhau) | mỗi lần đúng **1 × 201 và 19 × 409**; DB có đúng 1 dòng active |
| Cùng thí nghiệm khi bỏ unique index (đối chứng) | **15** và **9** (trên 20) request cùng thành công cho 1 ghế |
| Code gốc (trước khi sửa), 20 request đồng thời | **2** request cùng thành công cho 1 ghế |
| Redis `SET NX` giữ ghế, 20 người đồng thời | đúng 1 người giữ được; sau TTL người khác giữ được |

Các con số đo trên máy cục bộ với dữ liệu mẫu nhỏ; chúng chứng minh tính đúng đắn, **không phải benchmark hiệu năng**.
Workflow CI đã được viết nhưng **chưa được chạy trên GitHub** (chưa push).

## Endpoint (108)

Banners 5 · Booking 6 · Cinemas 6 · Film Formats 5 · Film Promotions 5 · Film Reviews 6 · Films 4 ·
Genres 6 · Halls 9 · Images 1 · Payment 4 · Payment Methods 6 · Seat Booking 7 · Seat Categories 5 ·
Services 5 · Showtimes 9 · Users 4 · Vouchers 7 · Authentication 5 · WebSocket (HTTP) 2 · root 1.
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

- **Cloudinary, MailerSend và sandbox VNPay thật chưa kiểm chứng.** IPN được test bằng request tự ký theo thuật toán
  VNPay (`tests/test_payment_ipn.py`), tức là kiểm tra handler của tôi, không phải cuộc gọi từ VNPay. Chưa đối chiếu với tài liệu/sandbox
  về các mã phản hồi và định dạng ngày.
- Chưa có test cho: upload ảnh, voucher. (Quyền sở hữu đánh giá đã có test; khi viết test phát hiện customer không xóa được
  đánh giá của chính mình do thiếu quyền `delete` trong RBAC, đã sửa.)
- Vi phạm ràng buộc DB không lường trước (FK, unique) được chuyển thành 4xx bằng handler chung (`INTEGRITY_ERROR` v.v.), không lộ SQL.
- Chỉ có hai vai trò: `ADMIN`, `CUSTOMER` (đã bỏ `STAFF`). Bảng `cities` chưa có API (chỉ seed bằng SQL).
- Router/use case `film_cast` và `film_trailer` có mã nhưng chưa có route; `PATCH/DELETE /films/{id}` chưa có.
- Rate limit chỉ áp cho `/auth/register|login|refresh`. Chưa có cache lịch chiếu hay đo hiệu năng.
- Không có đặt lại mật khẩu (`/auth/forgot-password` đã xóa vì cần email thật chưa kiểm chứng), không có xác minh email/2FA. Xem [docs/AUTH.md](docs/AUTH.md).
- Một lần chạy đầy đủ từng có 1 test (`test_forwarded_header_is_ignored_unless_proxy_is_trusted`) fail khi máy đang treo bất thường; **không tái hiện được** (3 lần chạy sau đều 128/128 (lúc đó chưa có test IPN)). Nghi do cửa sổ rate limit 60 giây trôi qua trong lúc máy đứng.
- Còn 68 chỗ khai báo model lệch schema thật (chủ yếu hình thức, xem [docs/DATABASE.md](docs/DATABASE.md)); `alembic check` chưa sạch nên chưa đưa vào CI.
- Một khóa dịch vụ cũ (đã bị gỡ khỏi mã) vẫn còn trong **lịch sử git** của commit gốc; cần xoay khóa đó và đổi mật khẩu admin cũ. Mã hiện tại không còn dùng nó.
- Windows: dùng `127.0.0.1` thay vì `localhost` cho Postgres khi chạy ngoài Docker
  (IPv6 làm kết nối treo); `tests/conftest.py` đã xử lý event loop cho Windows.
