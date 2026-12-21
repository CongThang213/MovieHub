# MovieHub API

Backend đặt vé xem phim viết bằng **Python / FastAPI**: quản lý phim, rạp, phòng chiếu, suất chiếu;
đặt vé có giữ ghế; thanh toán qua VNPay; xác thực JWT. Trọng tâm kỹ thuật là những chỗ khó của một hệ thống đặt vé:
**không bán trùng ghế, không xếp trùng suất chiếu, xử lý thanh toán an toàn khi bị gọi lặp**, và **xác thực/phân quyền chặt chẽ**.

> Phạm vi: chỉ có backend (REST API + WebSocket), chưa có giao diện. Chưa triển khai production.
> Các giới hạn đã biết nằm ở cuối tài liệu.

**Tài liệu chi tiết:** [Tổng quan hệ thống](docs/OVERVIEW.md) · [Xác thực và phân quyền](docs/AUTH.md) · [Cơ sở dữ liệu](docs/DATABASE.md)

## Điểm nổi bật
- **Không bán trùng ghế:** unique index một phần ở PostgreSQL (20 request đồng thời vào một ghế → luôn đúng 1×201 và 19×409).
- **Không xếp trùng suất chiếu:** exclusion constraint trong cùng một phòng.
- **Thanh toán VNPay an toàn khi bị gọi lặp:** IPN idempotent, ghế được giữ có thời hạn và gia hạn khi đang thanh toán.
- **Xác thực JWT tự viết:** refresh token xoay vòng có phát hiện dùng lại, blacklist Redis, bcrypt, rate limit; vai trò đọc từ database.
- **Phân quyền mặc định từ chối**, kiểm tra chủ sở hữu với booking, thanh toán, đánh giá.
- 108 endpoint HTTP (+1 WebSocket), 26 bảng, 111 use case, 11 migration, **149 test**, CI bằng GitHub Actions.

## Công nghệ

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

## Chạy thử nhanh (Docker)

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

## Kiểm thử
```bash
docker compose -f docker-compose.test.yml up -d --wait   # Postgres + Redis riêng cho test
pip install -r requirements-dev.txt
pytest -q
ruff check .
```
Test chạy trên database `moviehub_test` riêng; `tests/conftest.py` từ chối chạy nếu tên database không kết thúc bằng `_test`.
Chi tiết các nhóm test và số liệu đo: [docs/OVERVIEW.md](docs/OVERVIEW.md#11-kiểm-thử-và-ci).

## Cấu hình
Sao chép `.env.example` thành `.env` và điền giá trị thật (không commit `.env`). Bảng biến môi trường:
[docs/OVERVIEW.md](docs/OVERVIEW.md#10-cấu-hình). Ở production, `JWT_SECRET` (≥ 32 ký tự) là bắt buộc, thiếu thì ứng dụng không khởi động.

## Giới hạn đã biết
- VNPay (IPN test bằng request tự ký, chưa gọi sandbox), Cloudinary và MailerSend chưa kiểm chứng với tài khoản thật.
- Chưa có hoàn tiền; chưa có đặt lại mật khẩu, xác minh email, 2FA.
- Chưa có cache lịch chiếu, chưa đo hiệu năng/tải; chưa có test cho upload ảnh và voucher.

Danh sách đầy đủ: [docs/OVERVIEW.md](docs/OVERVIEW.md#13-giới-hạn-đã-biết).
