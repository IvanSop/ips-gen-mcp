from ips_gen_mcp.validation import build_ips_qr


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
    assert missing == {"account", "payee", "amount"}
    assert {issue.tag for issue in result.issues} == {"R", "N", "I"}
    assert result.defaults_used == {"payment_code": "289"}


def test_payment_code_defaults_to_289():
    result = build_ips_qr(
        account="845000000040484987",
        payee="JP EPS",
        amount="RSD10,00",
    )
    assert result.ok
    assert result.fields["SF"] == "289"
    assert result.text.endswith("|SF:289")
    assert result.defaults_used == {"payment_code": "289"}


def test_explicit_payment_code_is_not_marked_as_default():
    result = build_ips_qr(
        account="845000000040484987",
        payee="JP EPS",
        amount="RSD10,00",
        payment_code="189",
    )
    assert result.ok
    assert result.fields["SF"] == "189"
    assert result.defaults_used == {}


def test_format_rules_are_delegated_to_nbs():
    """The builder no longer enforces NBS format rules."""
    result = build_ips_qr(
        account="840-955845-10",
        payee="L1\nL2\nL3\nL4",
        amount="RSD.01",
        payment_code="18",
        payer="  Payer  ",
        purpose="X" * 100,
        reference="12 34",
    )
    assert result.ok
    assert "R:840-955845-10" in result.text
    assert "I:RSD.01" in result.text
    assert "SF:18" in result.text
    assert "P:  Payer  " in result.text
    assert "S:" + ("X" * 100) in result.text
    assert "RO:12 34" in result.text


def test_pipe_in_a_value_is_rejected():
    result = build_ips_qr(
        account="845000000040484987",
        payee="JP EPS|I:RSD1,00",
        amount="RSD10,00",
        payment_code="189",
    )
    assert not result.ok
    assert [issue.field for issue in result.issues] == ["payee"]
    assert result.issues[0].code == "invalid"


def test_empty_payer_never_produces_empty_p_tag():
    result = build_ips_qr(
        account="845000000040484987",
        payee="JP EPS",
        amount="RSD10,00",
        payment_code="189",
        payer="",
    )
    assert result.ok
    assert "|P:|" not in result.text
    assert "|P:" not in result.text
