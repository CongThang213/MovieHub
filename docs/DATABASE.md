# Cơ sở dữ liệu MovieHub

PostgreSQL 16, 26 bảng nghiệp vụ (+ `alembic_version`), 11 migration trong `migrations/versions/`.
Tài liệu này được đối chiếu với `\d` trên database test thật (đã chạy `alembic upgrade head`),
không chỉ dựa vào model. Kiểu cột: `id` là `varchar` (chuỗi); `users.id` là chuỗi chứa UUID do server sinh.

## Sơ đồ ER

```mermaid
erDiagram
  users ||--o{ bookings : "user_id"
  users ||--o{ film_reviews : "author_id"
  bookings ||--o{ booking_seats : "booking_id"
  bookings ||--o{ payments : "booking_id"
  payment_methods ||--o{ bookings : ""
  payment_methods ||--o{ payments : ""
  vouchers ||--o{ bookings : "voucher_id"
  showtimes ||--o{ booking_seats : "showtime_id"
  seats ||--o{ booking_seats : "seat_id"
  booking_seats ||--o{ ticket_services : ""
  services ||--o{ ticket_services : ""
  cities ||--o{ cinemas : ""
  cinemas ||--o{ halls : ""
  halls ||--o{ seat_rows : "CASCADE"
  seat_rows ||--o{ seats : "CASCADE"
  seat_categories ||--o{ seats : "category_id"
  halls ||--o{ showtimes : ""
  films ||--o{ showtimes : ""
  film_formats ||--o{ showtimes : ""
  films ||--o{ film_reviews : ""
  films ||--o{ film_trailers : ""
  films ||--o{ film_promotions : ""
  films ||--o{ film_genres : ""
  genres ||--o{ film_genres : ""
  films ||--o{ film_casts : ""
  casts ||--o{ film_casts : ""
  users { varchar id PK
    varchar email "unique lower(email)"
    varchar password_hash
    account_type account_type "CUSTOMER|ADMIN"
    boolean is_active }
  bookings { varchar id PK
    varchar status
    float total_price
    timestamp created_at }
  booking_seats { varchar id PK
    varchar showtime_id FK
    varchar seat_id FK
    boolean active }
  showtimes { varchar id PK
    timestamp start_time
    timestamp end_time }
  payments { varchar id PK
    varchar external_txn_id
    float amount
    varchar status }
  banners { varchar id PK }
  images { varchar id PK
    varchar owner_id "không có FK" }
```

`banners` và `images` không có khóa ngoại (`images.owner_id` trỏ tới user nhưng **không** có FK thật).

## Các bảng

| Nhóm | Bảng | Mô tả |
|---|---|---|
| Người dùng | `users` | Tài khoản: email, `password_hash` (bcrypt), `account_type` (`CUSTOMER`/`ADMIN`), `is_active`. |
| | `images` | Ảnh trên Cloudinary (`public_id`, `type`: AVATAR/FILM_*; `is_temp` cho ảnh chưa gắn). |
| Danh mục phim | `films` | Phim (`title` unique, thời lượng, ngày chiếu). |
| | `genres`, `film_genres` | Thể loại và bảng nối N-N với phim. |
| | `casts`, `film_casts` | Diễn viên và bảng nối (khóa chính ghép film_id+cast_id, có `role`). |
| | `film_trailers`, `film_promotions` | Trailer; khuyến mãi (enum `film_promotion`: DISCOUNT/FEATURED/PREMIERE/SPECIAL_EVENT). |
| | `film_reviews` | Đánh giá (`rating`, `author_id` → users). |
| | `film_formats` | Định dạng chiếu (2D/3D…) và phụ thu. |
| | `banners` | Banner trang chủ (thứ tự ưu tiên, thời gian hiển thị). |
| Rạp | `cities`, `cinemas`, `halls` | Thành phố → rạp → phòng chiếu. |
| | `seat_rows`, `seats`, `seat_categories` | Hàng ghế của phòng, từng ghế (tọa độ, ghế dành cho người khuyết tật), hạng ghế + giá gốc. |
| Lịch chiếu | `showtimes` | Suất chiếu = phòng + phim + định dạng + `start_time`/`end_time`. |
| Đặt vé | `bookings` | Một lần đặt: người dùng, `status`, `total_price`, voucher, phương thức TT. |
| | `booking_seats` | Mỗi dòng = một ghế trong một suất của booking; cột `active`, `ticket_code`. |
| | `ticket_services`, `services` | Dịch vụ kèm theo (bắp nước…) gắn với từng ghế, có `count`. |
| | `vouchers` | Mã giảm giá (`code` unique, `max_usage`, `used_count`). |
| Thanh toán | `payments` | Giao dịch của booking: `amount`, `status`, `external_txn_id`, `metadata` (json). |
| | `payment_methods` | Phương thức thanh toán (`active`, phụ thu). |

Giá trị `bookings.status`: `created`, `reserved`, `paid`, `cancelled`, `completed`.
Giá trị `payments.status`: `pending`, `success`, `completed`, `failed`, `refunded` (cột là `varchar`, không phải enum DB).

## Ràng buộc quan trọng

| Bảng | Ràng buộc | Ý nghĩa |
|---|---|---|
| `booking_seats` | **`UNIQUE (showtime_id, seat_id) WHERE active`** (`uq_booking_seats_active_showtime_seat`) | Một ghế trong một suất chỉ có tối đa 1 dòng "đang giữ/đã bán". |
| `booking_seats` | FK → `bookings`, `seats`, `showtimes`; index theo booking/seat/showtime | |
| `bookings` | FK `user_id`, `voucher_id`, `payment_method_id`; index `(status, created_at)` | Index theo trạng thái + thời gian tạo. |
| `showtimes` | **`EXCLUDE USING gist (hall_id WITH =, tsrange(start_time, end_time) WITH &&)`** (`ex_showtimes_no_overlap`); FK `hall_id`, `film_id`, `film_format_id`; index `start_time` | Một phòng không có hai suất chiếu chồng giờ (khoảng nửa mở `[start, end)`, nên suất sau có thể bắt đầu đúng lúc suất trước kết thúc). Cần extension `btree_gist`. |
| `payments` | FK `booking_id`, `payment_method_id`; index `booking_id` | **Không có** unique trên `external_txn_id`. |
| `users` | **`UNIQUE (lower(email))`** (`uq_users_email_lower`) | Email không phân biệt hoa thường. |
| `seat_rows`, `seats` | FK `ON DELETE CASCADE` (hall→rows→seats) | Xóa phòng thì xóa luôn sơ đồ ghế. |
| `films`, `vouchers` | `UNIQUE(title)`, `UNIQUE(code)` | |

Các FK còn lại là `NO ACTION` (mặc định): không xóa được cha khi còn con.

### Vì sao unique "một phần" cho ghế

Một ghế của một suất chiếu có thể xuất hiện **nhiều lần** trong `booking_seats` theo thời gian:
người A giữ ghế nhưng không trả tiền → booking hết hạn/bị hủy → người B đặt lại đúng ghế đó.
Nếu đặt `UNIQUE (showtime_id, seat_id)` thường thì dòng cũ của A chặn B mãi mãi. Nếu không có unique
mà chỉ kiểm tra "ghế đã bị đặt chưa?" bằng SELECT rồi INSERT, hai request đồng thời cùng thấy ghế trống
và cùng INSERT thành công (**race condition**; đo trên code gốc: 2 trong 20 request cùng thành công).

Giải pháp: cột `active` = true khi booking đang giữ/đã mua ghế; khi hủy/hết hạn đặt `active = false`
(giữ lại lịch sử). Index unique **chỉ tính các dòng `active = true`**, nên:
- hai request đồng thời cùng ghế → database cho đúng một INSERT, cái còn lại lỗi unique → API trả `409`;
- ghế được nhả lại sau khi hủy/hết hạn vì dòng cũ không còn `active`.

Kết quả đo: 20 request đồng thời → luôn đúng 1×201 + 19×409; khi bỏ index (đối chứng) 15 và 9 request cùng thành công.

## Lịch sử thay đổi schema (so với repo gốc)

- `a1f3c9d2b7e4`: thêm `booking_seats.active` + unique index một phần (chống đặt trùng).
- `b7d2e5f1a9c3`: thêm `users.password_hash` (user cũ nhận hash khóa `'!'`, không đăng nhập được),
  `users.is_active`; đổi `users.id` cũ sang UUID và cập nhật mọi FK (bookings, film_reviews, `images.owner_id`).
- `c4e8a1d7f2b6`: thêm unique `lower(email)`. Schema gốc **không có** unique cho `users.email`
  dù model khai báo `unique=True` (phát hiện qua test đăng ký đồng thời).
- `d5a9b3c1e7f8`: exclusion constraint chống chồng giờ chiếu. Use case đã có kiểm tra trước khi insert nhưng đó là
  check-then-insert nên bị race: 10 request đồng thời cùng tạo suất chồng giờ làm xuất hiện nhiều hơn 1 suất trong
  3/5 lần chạy; sau khi thêm constraint, 6/6 lần chạy đúng 1×201 + 9×409.
- `e8c2f4a6b1d3`: unique `film_formats.name`.
- Enum `account_type` chỉ còn `CUSTOMER`, `ADMIN` (đã bỏ `STAFF`).

Cả hai đường nâng cấp (database mới và database schema cũ có dữ liệu) đều có test trong `tests/test_migrations.py`.

## Model lệch schema thật (đã chạy so sánh)

`migrations/env.py` trước đây không import các entity nên `alembic check`/autogenerate thấy `target_metadata` rỗng
(đã sửa). Sau khi sửa, so sánh model với database tạo từ `alembic upgrade head` cho 69 khác biệt (còn 68 sau khi sửa `film_formats.name`):

| Loại | Số | Ý nghĩa |
|---|---|---|
| `modify_nullable` | 26 | Model khai báo `NOT NULL` (kiểu `Mapped[str]`) nhưng cột trong DB cho phép NULL (đa số là FK, ví dụ `showtimes.hall_id`, `payments.booking_id`). DB lỏng hơn model. |
| `remove_index` | 34 | Index `idx_*` có trong migration nhưng model không khai báo. Vô hại (DB vẫn có index). |
| `add_index` | 4 | Model khai báo `index=True` ở `casts`, `film_formats` nhưng migration không tạo index đó. |
| `modify_type` | 3 | Khác biểu diễn enum/TEXT (`images.type`, `film_promotions.type`, `casts.biography`), không đổi hành vi. |
| `remove_column` | 1 | `genres.description` có trong DB, model không có. |
| `remove_constraint` | 1 | `films.title` unique có trong DB, model không khai báo. |

Điểm đáng chú ý nhất là `film_formats.name`: model khai báo `unique=True` nhưng DB không có (cùng loại lỗi với
`users.email`). **Đã sửa** ở migration `e8c2f4a6b1d3`; vi phạm unique nay trả `409 ALREADY_EXISTS`.

68 khác biệt còn lại **cố ý chưa sửa**: đa số chỉ là khai báo hình thức (index/nullable có trong DB nhưng model
khai báo khác), sửa phải đụng hàng chục file model mà không đổi hành vi. Vì vậy `alembic check` hiện vẫn báo có thay đổi và chưa được đưa vào CI.
