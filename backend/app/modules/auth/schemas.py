from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, SecretStr, field_validator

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


class NewAccount(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: AccountEmail
    display_name: str = Field(default="", max_length=64)
    password: SecretStr = Field(min_length=9, max_length=256)

    @field_validator("display_name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("昵称包含无效字符")
        return value


class Registration(NewAccount):
    captcha_id: str = Field(min_length=1, max_length=128)
    captcha_code: str = Field(min_length=1, max_length=16)


class CaptchaRequest(BaseModel):
    previous_id: str | None = Field(default=None, max_length=128)
    theme: Literal["light", "dark"] = "light"


class CaptchaResponse(BaseModel):
    captcha_id: str
    image: str
    expires_in: int


class ManagedUser(BaseModel):
    id: int
    email: str
    display_name: str
    role: Literal["admin", "user"]
    is_active: bool


class UserPage(BaseModel):
    items: list[ManagedUser]
    total: int
