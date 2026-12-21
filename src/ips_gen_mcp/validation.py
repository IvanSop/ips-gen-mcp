"""Build and locally validate NBS IPS QR payloads.

The remote NBS service remains the authority on the full specification. Local
checks exist to catch missing required data and common mistakes early, with an
actionable error instead of a generic HTTP failure.
"""

from __future__ import annotations

import re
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

FIELD_LABELS = {
    "account": "payee account number (tag R)",
    "payee": "payee name and address (tag N)",
    "amount": "amount and currency (tag I)",
    "payer": "payer name and address (tag P)",
    "payment_code": "payment code (tag SF)",
    "purpose": "payment purpose (tag S)",
    "reference": "reference number (tag RO)",
}

REQUIRED_FIELDS = ("account", "payee", "amount", "payment_code")
OPTIONAL_FIELDS = ("payer", "purpose", "reference")

_ACCOUNT_RE = re.compile(r"^\d{18}$")
_PAYMENT_CODE_RE = re.compile(r"^\d{3}$")
_AMOUNT_RE = re.compile(r"^RSD(\d{1,12}),(\d{0,2})$")
_REFERENCE_RE = re.compile(r"^[0-9-]+$")
_FORBIDDEN_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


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

    @property
    def ok(self) -> bool:
        return not self.issues


def _clean_single_line(value: str) -> str:
    return value.strip()


def _validate_multiline(value: str, field: str, issues: list[Issue]) -> str:
    normalized = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    normalized = "\n".join(line.strip() for line in normalized.split("\n"))

    if "|" in normalized:
        issues.append(Issue(field, "Must not contain the '|' delimiter."))
    if _FORBIDDEN_CONTROL_RE.search(normalized):
        issues.append(Issue(field, "Contains an unsupported control character."))

    lines = normalized.split("\n")
    if len(lines) > 3:
        issues.append(Issue(field, "Must contain at most three lines."))
    if any(not line for line in lines):
        issues.append(Issue(field, "Must not contain an empty line."))
    character_count = sum(len(line) for line in lines)
    if character_count > 70:
        issues.append(Issue(field, "Must not exceed 70 characters."))

    return normalized.replace("\n", "\r\n")


def _validate_amount(value: str, issues: list[Issue]) -> str:
    amount = value.strip()
    if not _AMOUNT_RE.fullmatch(amount):
        issues.append(
            Issue(
                "amount",
                "Must be RSD followed by digits, a comma and zero to two decimals "
                "(for example RSD3596,13 or RSD1025,).",
            )
        )
        return amount
    if not 5 <= len(amount) <= 18:
        issues.append(Issue("amount", "Must contain between 5 and 18 characters."))
    return amount


def _validate_optional_single_line(
    value: str | None,
    field: str,
    max_length: int,
    issues: list[Issue],
) -> str | None:
    if value is None:
        return None
    cleaned = _clean_single_line(value)
    if not cleaned:
        return None
    if "|" in cleaned:
        issues.append(Issue(field, "Must not contain the '|' delimiter."))
    if "\n" in cleaned or "\r" in cleaned:
        issues.append(Issue(field, "Must be a single line."))
    if _FORBIDDEN_CONTROL_RE.search(cleaned):
        issues.append(Issue(field, "Contains an unsupported control character."))
    if len(cleaned) > max_length:
        issues.append(Issue(field, f"Must not exceed {max_length} characters."))
    return cleaned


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

    K, V and C are fixed to PR, 01 and 1 for a standard NBS IPS QR payment
    code. Optional fields are omitted entirely when they have no value.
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

    for field in REQUIRED_FIELDS:
        value = values[field]
        if value is None or not str(value).strip():
            issues.append(Issue(field, "Required.", code="missing"))

    fields: dict[str, str] = {"K": "PR", "V": "01", "C": "1"}

    if account is not None and account.strip():
        cleaned_account = account.strip()
        if not _ACCOUNT_RE.fullmatch(cleaned_account):
            issues.append(
                Issue(
                    "account",
                    "Must be exactly 18 digits, with no spaces or dashes "
                    "(for example 845000000040484987).",
                )
            )
        fields["R"] = cleaned_account

    if payee is not None and payee.strip():
        fields["N"] = _validate_multiline(payee, "payee", issues)

    if amount is not None and amount.strip():
        fields["I"] = _validate_amount(amount, issues)

    if payer is not None and payer.strip():
        fields["P"] = _validate_multiline(payer, "payer", issues)

    if payment_code is not None and payment_code.strip():
        cleaned_code = payment_code.strip()
        if not _PAYMENT_CODE_RE.fullmatch(cleaned_code):
            issues.append(
                Issue(
                    "payment_code",
                    "Must be exactly three digits (for example 189 or 289).",
                )
            )
        fields["SF"] = cleaned_code

    cleaned_purpose = _validate_optional_single_line(
        purpose, "purpose", 35, issues
    )
    if cleaned_purpose:
        fields["S"] = cleaned_purpose

    cleaned_reference = _validate_optional_single_line(
        reference, "reference", 25, issues
    )
    if cleaned_reference:
        if not _REFERENCE_RE.fullmatch(cleaned_reference):
            issues.append(
                Issue(
                    "reference",
                    "Must contain only digits and dashes, with no spaces "
                    "(for example 97163220000111111111000).",
                )
            )
        fields["RO"] = cleaned_reference

    if issues:
        return BuildResult(text="", fields=fields, issues=tuple(issues))

    parts = []
    for tag in TAG_ORDER:
        if tag in fields:
            parts.append(f"{tag}:{fields[tag]}")
    return BuildResult(text="|".join(parts), fields=fields, issues=())


def validate_qr_text(qr_text: str | None) -> list[Issue]:
    """Check the local structure of raw NBS IPS QR text.

    This lightweight check is intentionally not a full specification
    validator. The NBS /validate endpoint provides the authoritative result.
    """

    issues: list[Issue] = []
    if qr_text is None or not qr_text.strip():
        return [Issue("qr_text", "Required.", code="missing")]

    if qr_text != qr_text.strip():
        issues.append(Issue("qr_text", "Must not start or end with whitespace."))
    if qr_text.startswith("|"):
        issues.append(Issue("qr_text", "Must not start with '|'."))
    if qr_text.endswith("|"):
        issues.append(Issue("qr_text", "Must not end with '|'."))

    seen: dict[str, str] = {}
    for segment in qr_text.split("|"):
        if not segment:
            continue
        if ":" not in segment:
            issues.append(
                Issue("qr_text", "Every field must have the form TAG:value.")
            )
            continue
        tag, value = segment.split(":", 1)
        if tag in seen:
            issues.append(Issue("qr_text", f"Tag {tag} occurs more than once."))
        seen[tag] = value

    for tag in ("K", "V", "C", "R", "N", "I", "SF"):
        if not seen.get(tag):
            issues.append(
                Issue(f"qr_{tag}", f"Required tag {tag} is missing or empty.")
            )
    return issues
