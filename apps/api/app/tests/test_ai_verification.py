from types import SimpleNamespace

from app.models.ai import AIClaimStatus
from app.services.ai.verification import audit_claims, confidence_score


def sources():
    return [
        SimpleNamespace(source_key="S1", text="The agreement was executed on 12 March 2026 by ABC and XYZ."),
        SimpleNamespace(source_key="S2", text="The respondent denied receiving payment under the agreement."),
    ]


def test_supported_claim_with_known_source():
    audits = audit_claims("The agreement was executed on 12 March 2026. [S1]", sources())
    assert audits[0].status == AIClaimStatus.SUPPORTED


def test_uncited_substantive_claim_is_flagged():
    audits = audit_claims("The agreement was executed on 12 March 2026.", sources())
    assert audits[0].status == AIClaimStatus.UNCITED


def test_invented_source_key_is_hard_flag():
    audits = audit_claims("The agreement was executed on 12 March 2026. [S99]", sources())
    assert audits[0].status == AIClaimStatus.INVALID_SOURCE


def test_low_overlap_source_is_flagged_for_review():
    audits = audit_claims("The Supreme Court conclusively prohibited every form of termination. [S2]", sources())
    assert audits[0].status == AIClaimStatus.WEAK_SUPPORT


def test_insufficiency_statement_does_not_require_citation():
    audits = audit_claims("Not established from the provided sources.", sources())
    assert audits[0].status == AIClaimStatus.NON_SUBSTANTIVE


def test_two_sentences_keep_their_own_trailing_source_markers():
    audits = audit_claims(
        "The agreement was executed on 12 March 2026. [S1] The respondent denied receiving payment. [S2]",
        sources(),
    )
    assert len(audits) == 2
    assert audits[0].cited_source_keys == ["S1"]
    assert audits[1].cited_source_keys == ["S2"]


def test_confidence_is_high_when_everything_is_supported():
    claims = audit_claims("The agreement was executed on 12 March 2026. [S1]", sources())
    result = confidence_score(claims, [])
    assert result["score"] >= 0.9
    assert result["components"]["support"] == 1.0
    assert result["components"]["source_integrity"] == 1.0
    assert result["components"]["coverage"] == 1.0


def test_confidence_drops_when_claims_are_uncited():
    claims = audit_claims("The agreement was executed on 12 March 2026.", sources())
    result = confidence_score(claims, [])
    assert result["counts"]["uncited"] == 1
    assert result["components"]["coverage"] == 0.0
    assert result["score"] < 0.8


def test_invalid_source_floors_the_confidence():
    """A run that cites nothing real cannot be trusted, however polished."""
    claims = audit_claims("The agreement was executed on 12 March 2026. [S99]", sources())
    result = confidence_score(claims, [])
    assert result["components"]["source_integrity"] == 0.0
    assert result["score"] < 0.6


def test_an_answer_with_no_substantive_claims_is_neither_praised_nor_punished():
    claims = audit_claims("Not established from the provided sources.", sources())
    result = confidence_score(claims, [])
    assert result["score"] == 1.0
    assert result["counts"]["substantive_claims"] == 0
