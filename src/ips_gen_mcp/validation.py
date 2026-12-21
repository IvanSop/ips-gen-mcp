"""Build NBS IPS QR payloads with minimal local pre-validation.

The NBS API is the authority for payment-data format rules. Local checks only
cover what is needed to construct the payload:

* required inputs are present;
* values do not contain ``|``, which would inject or corrupt tags.

Everything else is sent to NBS, so local rules cannot drift ahead of the
service and reject data NBS still accepts.
"""

from __future__ import annotations

from dataclasses import dataclass

# NBS IPS QR tags in the order used by the examples in the API document.
TAG_ORDER = ("K", "V", "C", "R", "N", "I", "P", "SF", "S", "RO")

TAG_FOR_FIELD = {
    "account": "R",
    "payee": "N",
    "amount": "I",
    "payer": "P",
    "payment_code": "SF",
    "purpose": "S",
    "reference": "RO",
}

REQUIRED_FIELDS = ("account", "payee", "amount")
DEFAULT_PAYMENT_CODE = "289"


@dataclass(frozen=True)
class Issue:
    field: str
    message: str
    code: str = "invalid"

    @property
    def tag(self) -> str:
        return TAG_FOR_FIELD.get(self.field, self.field)

    def as_dict(self) -> dict[str, str]:
        return {
            "field": self.field,
            "tag": self.tag,
            "code": self.code,
            "message": self.message,
        }


@dataclass(frozen=True)
class BuildResult:
    text: str
    fields: dict[str, str]
    issues: tuple[Issue, ...]
    defaults_used: dict[str, str]

    @property
    def ok(self) -> bool:
        return not self.issues


def _is_present(value: str | None) -> bool:
    return value is not None and bool(value.strip())


def _normalize_newlines(value: str) -> str:
    # Multi-line tags N and P use CRLF in the NBS examples.
    return (
        value.replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\n", "\r\n")
    )


def build_ips_qr(
    *,
    account: str | None = None,
    payee: str | None = None,
    amount: str | None = None,
    payment_code: str | None = None,
    payer: str | None = None,
    purpose: str | None = None,
    reference: str | None = None,
) -> BuildResult:
    """Build an NBS IPS QR payload from user-facing values.

    K, V and C are fixed to PR, 01 and 1 for an NBS IPS QR payment-order code.
    Optional fields are omitted entirely when they have no value; an empty
    ``P`` tag (``|P:|``) is never emitted.
    """

    issues: list[Issue] = []
    values: dict[str, str | None] = {
        "account": account,
        "payee": payee,
        "amount": amount,
        "payment_code": payment_code,
        "payer": payer,
        "purpose": purpose,
        "reference": reference,
    }

    fields: dict[str, str] = {"K": "PR", "V": "01", "C": "1"}
    defaults_used: dict[str, str] = {}
    for field, value in values.items():
        if not _is_present(value):
            if field in REQUIRED_FIELDS:
                issues.append(Issue(field, "Required.", code="missing"))
            elif field == "payment_code":
                fields["SF"] = DEFAULT_PAYMENT_CODE
                defaults_used["payment_code"] = DEFAULT_PAYMENT_CODE
            continue
        assert value is not None
        if "|" in value:
            issues.append(
                Issue(
                    field,
                    "Must not contain '|', which separates NBS IPS QR tags.",
                )
            )
            continue
        if field in ("payee", "payer"):
            value = _normalize_newlines(value)
        fields[TAG_FOR_FIELD[field]] = value

    if issues:
        return BuildResult(
            text="",
            fields=fields,
            issues=tuple(issues),
            defaults_used=defaults_used,
        )

    parts = []
    for tag in TAG_ORDER:
        if tag in fields:
            parts.append(f"{tag}:{fields[tag]}")
    return BuildResult(
        text="|".join(parts),
        fields=fields,
        issues=(),
        defaults_used=defaults_used,
    )
