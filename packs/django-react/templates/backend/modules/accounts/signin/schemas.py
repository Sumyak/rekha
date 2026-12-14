from ninja import Schema

from modules.accounts.roles import Role


class Me(Schema):
    id: int
    role: Role
    screens: list[str]
