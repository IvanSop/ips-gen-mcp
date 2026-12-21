from ips_gen_mcp.validation import (
    build_ips_qr,
    validate_qr_text,
)


def test_build_full_qr():
    result = build_ips_qr(
        account="845000000040484987",
        payee="JP EPS BEOGRAD\nBALKANSKA 13",
        amount="RSD3596,13",
        payment_code="189",
        payer="MRĐO MAČKATOVIĆ\nŽUPSKA 13\nBEOGRAD 6",
        purpose="UPLATA PO RAČUNU ZA EL. ENERGIJU",
        reference="97163220000111111111000",
    )
    assert result.ok
    assert result.text == (
        "K:PR|V:01|C:1|R:845000000040484987|"
        "N:JP EPS BEOGRAD\r\nBALKANSKA 13|"
        "I:RSD3596,13|"
        "P:MRĐO MAČKATOVIĆ\r\nŽUPSKA 13\r\nBEOGRAD 6|"
        "SF:189|S:UPLATA PO RAČUNU ZA EL. ENERGIJU|"
        "RO:97163220000111111111000"
    )
    assert result.fields["K"] == "PR"
    assert result.fields["V"] == "01"
    assert result.fields["C"] == "1"


def test_optional_fields_are_omitted():
    result = build_ips_qr(
        account="845000000040484987",
        payee="JP EPS",
        amount="RSD0,01",
        payment_code="189",
        payer="",
        purpose=None,
        reference=" ",
    )
    assert result.ok
    assert "|P:" not in result.text
    assert "|S:" not in result.text
    assert "|RO:" not in result.text
    assert result.text.endswith("|SF:189")


def test_all_required_fields_reported_missing():
    result = build_ips_qr()
    assert not result.ok
    missing = {issue.field for issue in result.issues if issue.code == "missing"}
    assert missing == {"account", "payee", "amount", "payment_code"}
    assert {issue.tag for issue in result.issues} == {"R", "N", "I", "SF"}


def test_invalid_values_are_reported():
    result = build_ips_qr(
        account="840-955845-10",
        payee="L1\nL2\nL3\nL4",
        amount="RSD.01",
        payment_code="18",
        reference="12 34",
    )
    fields = {issue.field for issue in result.issues}
    assert fields == {"account", "payee", "amount", "payment_code", "reference"}


def test_amount_decimal_delimiter_matches_nbs():
    base = {
        "account": "845000000040484987",
        "payee": "JP EPS",
        "payment_code": "189",
    }
    for valid_amount in ("RSD3596,13", "RSD3596,1", "RSD3596,", "RSD0,00"):
        assert build_ips_qr(amount=valid_amount, **base).ok
    for invalid_amount in ("RSD3596.13", "RSD3596", "RSD3596,123"):
        assert not build_ips_qr(amount=invalid_amount, **base).ok


def test_raw_text_validation_reports_missing_tags():
    issues = validate_qr_text("K:PR|V:01|C:1|R:845000000040484987|N:JP EPS|I:RSD1,00|")
    messages = " ".join(issue.message for issue in issues)
    assert "Must not end with '|'" in messages
    assert "SF" in messages
