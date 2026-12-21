import enum


class AccountType(str, enum.Enum):
    ADMIN = "admin"
    CUSTOMER = "customer"
