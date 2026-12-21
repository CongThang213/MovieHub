from datetime import datetime, date
from typing import Optional, List

from sqlalchemy import Boolean, DateTime, Date, Enum, Index, String, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.domain.enums.account_type import AccountType
from src.infrastructure.database.init_database import Base


class UserEntity(Base):
    __tablename__ = "users"
    __table_args__ = (
        # Emails are unique regardless of case (see migration c4e8a1d7f2b6)
        Index("uq_users_email_lower", func.lower(text("email")), unique=True),
    )

    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    account_type: Mapped[AccountType] = mapped_column(
        nullable=False,
        type_=Enum(AccountType, name="account_type", create_type=False),
        default=AccountType.CUSTOMER,
    )
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    date_of_birth: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now
    )

    # Relationships
    bookings: Mapped[List["BookingEntity"]] = relationship(
        "BookingEntity", back_populates="user"
    )
    reviews: Mapped[List["FilmReviewEntity"]] = relationship(
        "FilmReviewEntity", back_populates="author"
    )
    image: Mapped["ImageEntity"] = relationship(
        "ImageEntity",
        primaryjoin="UserEntity.id == foreign(ImageEntity.owner_id)",
        viewonly=True,
    )
