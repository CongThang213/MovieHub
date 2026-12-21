# Xác thực & phân quyền (tự viết, JWT)

Hệ thống xác thực tự viết, không dùng dịch vụ bên ngoài. Mọi thứ dưới đây có trong mã và có test (`tests/test_auth_core.py`,
`tests/test_auth_flows.py`).

## Tóm tắt thiết kế

| Thành phần | Lựa chọn |
|---|---|
| Mật khẩu | bcrypt (12 vòng), tối thiểu 8 ký tự, tối đa 72 byte (giới hạn của bcrypt), không tự cắt khoảng trắng; băm chạy trong thread để không chặn event loop |
| Access token | JWT HS256 (cố định thuật toán), sống 15 phút, mang `sub`, `jti`, `exp`, `iat`, `type` |
| Refresh token | JWT sống 7 ngày, **xoay vòng**: mỗi lần refresh cấp cặp mới, token cũ bị đánh dấu đã dùng |
| Vai trò | **Không nằm trong token**; mỗi request đọc `account_type` và `is_active` từ database |
| Redis | `bl:<jti>` token đã thu hồi/đã dùng, `fam:<fid>` phiên bị thu hồi, `rl:*` bộ đếm rate limit, `loginfail:*` đếm đăng nhập sai |
| Rate limit | register 5/giờ/IP, login 5/phút/IP, refresh 10/phút/IP → `429` + `Retry-After` |
| Secret | `JWT_SECRET` từ biến môi trường; `ENVIRONMENT=production` mà secret thiếu/mặc định/ngắn hơn 32 ký tự thì **app không khởi động** |

## Đăng nhập

```mermaid
sequenceDiagram
  participant C as Client
  participant API
  participant R as Redis
  participant DB as PostgreSQL
  C->>API: POST /auth/login {email, password}
  API->>R: rate limit theo IP (5/phút)
  API->>DB: tìm user theo email (lower)
  Note over API: email lạ vẫn chạy bcrypt với hash giả → thời gian và thông báo lỗi giống sai mật khẩu
  API->>API: bcrypt verify
  API-->>C: 200 {access, refresh} (cùng một family id mới) hoặc 401 "Invalid email or password"
```

## Refresh (xoay vòng + phát hiện dùng lại)

```mermaid
sequenceDiagram
  participant C as Client
  participant API
  participant R as Redis
  C->>API: POST /auth/refresh {refresh_token}
  API->>API: kiểm tra chữ ký, type=refresh, hạn
  API->>R: SET bl:<jti> NX EX (đánh dấu đã dùng)
  alt SET thành công (lần dùng đầu)
    API-->>C: 200 cặp token mới, cùng family
  else đã tồn tại (token bị dùng lại)
    API->>R: thu hồi cả family (fam:<fid>)
    API-->>C: 401
  end
```

Nếu kẻ trộm và người dùng thật cùng giữ một refresh token, lần dùng thứ hai làm hỏng cả chuỗi:
mọi token cùng family bị thu hồi và phải đăng nhập lại. `SET NX` là thao tác nguyên tử nên hai
refresh đồng thời với cùng một token chỉ có một bên thành công (bên kia bị coi là dùng lại; đã có test).

## Đăng xuất

`POST /auth/logout`: đưa `jti` của access token vào blacklist (TTL = thời gian còn lại của token)
và thu hồi family của phiên → refresh token của phiên đó cũng vô hiệu.

## Mỗi request

`AuthMiddleware` → giải mã access token → kiểm tra không bị thu hồi (`bl:`/`fam:`) → **đọc user từ DB**
→ từ chối nếu `is_active = false` → RBAC (mặc định từ chối: đường dẫn chưa khai báo chỉ admin dùng).
Vì vậy đổi vai trò hoặc khóa tài khoản có hiệu lực ngay, không phải chờ token hết hạn.

## Chống brute-force mà không khóa tài khoản

- Giới hạn theo IP như bảng trên.
- Theo email: đếm đăng nhập sai (băm SHA-256 email, 15 phút) và **chỉ làm chậm** thêm tối đa 2 giây,
  không khóa. Lý do: khóa theo email cho phép kẻ tấn công khóa tài khoản của người khác.
- **IP client**: mặc định chỉ dùng IP của kết nối TCP. `X-Forwarded-For` chỉ được tin khi kết nối đến từ
  địa chỉ trong `TRUSTED_PROXIES`; ngược lại ai cũng giả header để né rate limit (có test). Dockerfile
  chạy uvicorn với `--no-proxy-headers` vì lý do này.

## WebSocket

Token **không** đặt trong URL/query string (sẽ lọt vào log của proxy/uvicorn). Server `accept` kết nối rồi
yêu cầu tin nhắn đầu tiên `{"action":"auth","token":"<access token>"}` trong 10 giây, nếu không thì đóng kết nối.
Giới hạn: token được kiểm tra khi xác thực ban đầu; tôi chưa làm cơ chế ngắt kết nối đang mở khi token hết hạn hoặc người dùng đăng xuất.

## Đã biết / chưa làm

- Redis chết → các thao tác cần Redis **từ chối (fail closed)** thay vì bỏ qua kiểm tra thu hồi.
- Không có đặt lại mật khẩu (`/auth/forgot-password` đã bị xóa vì cần dịch vụ email thật, chưa kiểm chứng).
- Không có xác minh email, không có 2FA.
- Token lưu phía client (không dùng cookie HttpOnly), nên phía frontend phải tự bảo vệ chống XSS.
- Đổi JWT secret sẽ làm mọi token đang lưu hành mất hiệu lực (chưa hỗ trợ xoay khóa liên tục).
- Tài khoản demo (`scripts/seed.py`) dùng mật khẩu **chỉ dành cho dev**; seed từ chối chạy ở production
  nếu thiếu `SEED_ADMIN_PASSWORD`/`SEED_USER_PASSWORD` hoặc dùng mật khẩu dev.
