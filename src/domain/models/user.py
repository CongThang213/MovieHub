from dataclasses import dataclass, field
from datetime import datetime, date
from typing import Optional
from uuid import uuid4

from src.domain.enums.account_type import AccountType


@dataclass
class User:
    id: str = field(default_factory=lambda: str(uuid4()))
    name: str = ""
    email: str = ""
    account_type: AccountType = AccountType.CUSTOMER
    date_of_birth: Optional[date] = None
    created_at: datetime = field(default_factory=datetime.now)
    # bcrypt hash; never exposed through API schemas
    password_hash: Optional[str] = field(default=None, repr=False)
    is_active: bool = True

    def get_age(self) -> Optional[int]:
        if self.date_of_birth:
            today = date.today()
            age = (
                today.year
                - self.date_of_birth.year
                - (
                    (today.month, today.day)
                    < (self.date_of_birth.month, self.date_of_birth.day)
                )
            )
            return age
        return None
