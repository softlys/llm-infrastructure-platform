"""Public request contracts. Reject unknown generation options instead of ignoring them."""

from typing import Annotated, Literal

from email_validator import EmailNotValidError, validate_email
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    field_validator,
    model_validator,
)

type Role = Literal["admin", "user"]
type Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[\w .:/-]+$"),
]
type ModelName = Annotated[
    str, StringConstraints(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9._:/-]+$")
]
type Ref = Annotated[str, StringConstraints(max_length=100, pattern=r"^UPSTREAM_[A-Z0-9_]+$")]
type Positive = Annotated[int, Field(gt=0, le=1_000_000_000)]
type Source = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]
type Context = Annotated[int, Field(ge=32, le=10_000_000)]
type Password = Annotated[SecretStr, Field(min_length=12, max_length=256)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Patch(Input):
    @model_validator(mode="after")
    def non_null(self) -> "Patch":
        for key, value in self.model_dump(exclude_unset=True).items():
            if value is None and key not in {"secret_ref", "fallback_id", "quantization"}:
                raise ValueError(f"{key} cannot be null")
        return self


class Credentials(Input):
    email: str = Field(max_length=254)
    password: SecretStr = Field(min_length=1, max_length=256)

    @field_validator("email")
    @classmethod
    def normalize(cls, email: str) -> str:
        try:
            return validate_email(
                email.strip(), test_environment=True, check_deliverability=False
            ).normalized.lower()
        except EmailNotValidError as exc:
            raise ValueError("Invalid email") from exc


class UserCreate(Credentials):
    password: Password
    role: Role = "user"
    rpm: Positive = 60
    daily_quota: Positive = 1000


class UserEdit(Patch):
    role: Role | None = None
    active: bool | None = None
    rpm: Positive | None = None
    daily_quota: Positive | None = None


class PasswordEdit(Input):
    current_password: SecretStr = Field(max_length=256)
    new_password: Password


class KeyCreate(Input):
    name: Name


class BackendCreate(Input):
    name: Name
    kind: Literal["ngram", "vllm", "llamacpp", "openai"]
    base_url: Source | None = None
    secret_ref: Ref | None = None
    active: bool = True
    streaming: bool = True
    usage: bool = True
    temperature: bool = True


class BackendEdit(Patch):
    base_url: Source | None = None
    secret_ref: Ref | None = None
    active: bool | None = None
    streaming: bool | None = None
    usage: bool | None = None
    temperature: bool | None = None


class ModelCreate(Input):
    name: ModelName
    source: Source
    version: Name = "1"
    backend_id: Positive
    fallback_id: Positive | None = None
    context_length: Context = 4096
    quantization: Name | None = None
    admin_only: bool = False
    active: bool = True


class ModelEdit(Patch):
    source: Source | None = None
    version: Name | None = None
    backend_id: Positive | None = None
    fallback_id: Positive | None = None
    context_length: Context | None = None
    quantization: Name | None = None
    admin_only: bool | None = None
    active: bool | None = None


class Message(Input):
    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1, max_length=500000)


class StreamOptions(Input):
    include_usage: bool = False


class Chat(Input):
    model: ModelName
    messages: list[Message] = Field(min_length=1, max_length=256)
    max_tokens: int = Field(default=128, ge=1, le=65536)
    stream: bool = False
    stream_options: StreamOptions | None = None
    temperature: float | None = Field(default=None, ge=0, le=2)

    @model_validator(mode="after")
    def validate_stream_options(self) -> "Chat":
        if self.stream_options and not self.stream:
            raise ValueError("stream_options requires streaming")
        return self
