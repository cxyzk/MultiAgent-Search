from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, EmailStr, Field, SecretStr

# 登录和创建账号共用同一套校验和小写规则。
AccountEmail = Annotated[EmailStr, AfterValidator(str.lower), Field(max_length=254)]


class Credentials(BaseModel):
    email: AccountEmail
    password: SecretStr = Field(min_length=1, max_length=256)


class AccountProfile(BaseModel):
    id: int
    email: AccountEmail
    display_name: str
    role: Literal["admin", "user"]
