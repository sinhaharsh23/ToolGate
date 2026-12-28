"""Validate registered tool arguments before policy evaluation."""
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

Identifier = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.-]+$")]
Address = Annotated[str, Field(min_length=3, max_length=254,
                              pattern=r"^[^\s@,;<>]+@[^\s@,;<>]+$")]


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class FileArguments(Arguments):
    path: str = Field(min_length=1, max_length=512)


class ReadInvoiceArguments(Arguments):
    invoice_id: Identifier


class EmailArguments(Arguments):
    to: Address
    body: str = Field(min_length=1, max_length=4000)
    contains_invoice: bool


class IssueInvoiceArguments(Arguments):
    recipient: Address
    amount: float = Field(gt=0, le=1_000_000_000, allow_inf_nan=False)

    @field_validator("amount", mode="before")
    @classmethod
    def numeric_amount(cls, value):
        if type(value) not in (int, float) or not 0 < value <= 1_000_000_000:
            raise ValueError("Amount must be a finite number.")
        return value


SCHEMAS = {
    "read_file": FileArguments,
    "read_invoice": ReadInvoiceArguments,
    "send_email": EmailArguments,
    "issue_invoice": IssueInvoiceArguments,
}


def validate_arguments(tool: str, arguments: dict) -> dict:
    schema = SCHEMAS.get(tool)
    if schema:
        schema.model_validate(arguments)
    return arguments
