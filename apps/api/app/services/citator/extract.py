"""Read treatment out of a citing paragraph, conservatively.

The calibration here is deliberate and one-sided. A missed treatment costs a
lawyer a search they would have done anyway; a wrong `overruled` on a case they
then decline to cite — or a wrong `followed` on a case that is no longer good
law — costs them the argument. So a pattern fires only on phrasing that is
unambiguous in Indian judgment prose, and everything else stays `CITED`, which
claims nothing beyond "this case was mentioned".

Three rules keep it honest:

* The phrase must be near the citation, not merely in the same paragraph. A
  paragraph that distinguishes case A and follows case B must not mark both as
  distinguished.
* Negation flips nothing silently. "We are not inclined to follow" is not
  "followed" with a negation the reader has to spot; it matches its own
  pattern.
* Every match returns the sentence it fired on, verbatim, so the lawyer
  reviewing it reads what the court actually wrote rather than a label.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.models.citator import TreatmentKind

#: Sentence boundaries in judgment prose. The hard part is that legal writing
#: is dense with full stops that end nothing: "Ramesh v. State", "A. M.
#: Khanwilkar", "(2021) 4 S.C.C. 1", "Ltd.", "No. 42". Splitting naively on
#: ". " cuts a case name in half, and a treatment phrase then lands in a
#: different "sentence" from the citation it refers to — which silently
#: suppresses the match rather than producing a visible error.
#:
#: Each lookbehind below is one such abbreviation. They are fixed-width, as
#: Python's `re` requires.
_SENTENCE_SPLIT = re.compile(
    r"(?<=[.;:])"
    r"(?<!\bv\.)(?<!\bvs\.)(?<!\bNo\.)(?<!\bNos\.)(?<!\bAnr\.)(?<!\bOrs\.)"
    r"(?<!\bLtd\.)(?<!\bPvt\.)(?<!\bCo\.)(?<!\bJ\.)(?<!\bSec\.)(?<!\bArt\.)"
    r"(?<!\bMr\.)(?<!\bMrs\.)(?<!\bDr\.)(?<!\bHon\.)"
    r"(?<![A-Z]\.)"
    r"\s+(?=[A-Zऀ-ॿ])"
    r"|\n+"
)

@dataclass(frozen=True)
class TreatmentRule:
    code: str
    treatment: TreatmentKind
    pattern: re.Pattern[str]
    confidence: float
    #: A rule that decides the paragraph on its own, regardless of what else
    #: matched. Overruling language is explicit and rare enough to trust.
    decisive: bool = False


def _rule(
    code: str,
    treatment: TreatmentKind,
    expression: str,
    confidence: float,
    *,
    decisive: bool = False,
) -> TreatmentRule:
    return TreatmentRule(
        code=code,
        treatment=treatment,
        pattern=re.compile(expression, re.IGNORECASE),
        confidence=confidence,
        decisive=decisive,
    )


#: Ordered most destructive first. The first decisive match wins outright;
#: otherwise the highest-severity match wins, because a paragraph that both
#: follows one point and doubts another is, for the cited case, doubted.
_RULES: tuple[TreatmentRule, ...] = (
    _rule(
        "overruled.express",
        TreatmentKind.OVERRULED,
        r"\b(?:is|are|stands?|hereby)\s+(?:expressly\s+)?overrul(?:ed|es?)\b"
        r"|\bwe\s+overrule\b"
        r"|\boverrul(?:ed|es)\s+(?:the\s+)?(?:decision|judgment|view|ratio)\b",
        0.95,
        decisive=True,
    ),
    _rule(
        "overruled.no_longer_good_law",
        TreatmentKind.OVERRULED,
        r"\bno\s+longer\s+(?:be\s+)?good\s+law\b|\bceases?\s+to\s+be\s+good\s+law\b"
        r"|\bnot\s+good\s+law\b",
        0.9,
        decisive=True,
    ),
    _rule(
        "not_followed.express",
        TreatmentKind.NOT_FOLLOWED,
        r"\b(?:we\s+are\s+)?(?:un(?:able)|not\s+(?:able|inclined|persuaded))\s+to\s+follow\b"
        r"|\bdecline[sd]?\s+to\s+follow\b"
        r"|\brespectfully\s+disagree\b"
        r"|\bcannot\s+(?:accept|subscribe\s+to)\s+the\s+view\b",
        0.85,
    ),
    _rule(
        "doubted.express",
        TreatmentKind.DOUBTED,
        r"\bcorrectness\s+(?:of\s+.{0,60})?(?:is|has\s+been)\s+doubted\b"
        r"|\bwe\s+(?:have\s+)?doubts?\s+(?:about|as\s+to)\s+the\s+correctness\b"
        r"|\brequires?\s+reconsideration\b"
        r"|\breferred\s+to\s+a\s+larger\s+bench\b",
        0.8,
    ),
    _rule(
        "distinguished.express",
        TreatmentKind.DISTINGUISHED,
        r"\b(?:is|are|stands?)\s+distinguish(?:ed|able)\b"
        r"|\bwe\s+distinguish\b"
        r"|\bdistinguishable\s+on\s+(?:the\s+)?facts\b"
        r"|\bhas\s+no\s+application\s+to\s+the\s+(?:facts|present\s+case)\b"
        r"|\bis\s+(?:clearly\s+)?inapplicable\b",
        0.8,
    ),
    _rule(
        "explained.express",
        TreatmentKind.EXPLAINED,
        r"\bexplain(?:ed|ing)\s+the\s+(?:ratio|scope|principle|ambit)\b"
        r"|\bclarified\s+the\s+(?:position|principle)\s+laid\s+down\b",
        0.7,
    ),
    _rule(
        "approved.express",
        TreatmentKind.APPROVED,
        r"\b(?:is|are|stands?|hereby)\s+approved\b"
        r"|\bwe\s+approve\s+(?:of\s+)?the\s+(?:view|reasoning|ratio)\b"
        r"|\blays?\s+down\s+the\s+correct\s+(?:law|position)\b",
        0.85,
    ),
    _rule(
        "followed.express",
        TreatmentKind.FOLLOWED,
        r"\b(?:is|are|stands?)\s+followed\b"
        r"|\bwe\s+(?:respectfully\s+)?follow\b"
        r"|\bfollowing\s+the\s+(?:decision|judgment|ratio|dictum)\b"
        r"|\bbound\s+by\s+the\s+(?:decision|ratio|judgment)\b",
        0.85,
    ),
    _rule(
        "relied_on.express",
        TreatmentKind.RELIED_ON,
        r"\b(?:we\s+)?(?:place|placing|placed)\s+reliance\s+(?:up)?on\b"
        r"|\b(?:is|are|has\s+been|was)\s+relied\s+(?:up)?on\b"
        r"|\breliance\s+(?:is|was)\s+placed\s+(?:up)?on\b",
        0.75,
    ),
    _rule(
        # "Relied on" needs a judicial subject to count as treatment. Bare
        # "relied on" is usually counsel relying, and a party's reliance says
        # nothing about the authority's standing — recording it as positive
        # treatment would inflate the citator with argument rather than
        # judicial reasoning.
        "relied_on.by_court",
        TreatmentKind.RELIED_ON,
        r"\b(?:court|bench|we|their\s+lordships)\s*,?\s+"
        r"(?:ha(?:s|ve)\s+)?relied\s+(?:up)?on\b"
        # "Khanwilkar, J. relied on" — the judge's suffix is the subject.
        r"|\bJ\.\s+(?:ha(?:s|ve)\s+)?relied\s+(?:up)?on\b",
        0.75,
    ),
)

#: Severity order for resolving a paragraph with several matches. Higher wins.
_SEVERITY: dict[TreatmentKind, int] = {
    TreatmentKind.OVERRULED: 100,
    TreatmentKind.NOT_FOLLOWED: 90,
    TreatmentKind.DOUBTED: 80,
    TreatmentKind.DISTINGUISHED: 70,
    TreatmentKind.EXPLAINED: 40,
    TreatmentKind.APPROVED: 30,
    TreatmentKind.FOLLOWED: 20,
    TreatmentKind.RELIED_ON: 10,
    TreatmentKind.CITED: 0,
}


@dataclass(frozen=True)
class ExtractedTreatment:
    treatment: TreatmentKind
    rule_code: str | None
    confidence: float
    evidence_quote: str


#: What a paragraph that mentions a case without saying anything about it gets.
NEUTRAL = ExtractedTreatment(
    treatment=TreatmentKind.CITED,
    rule_code=None,
    confidence=0.0,
    evidence_quote="",
)


def split_sentences(text: str) -> list[str]:
    """Split a paragraph into sentences without cutting citations apart."""
    if not text or not text.strip():
        return []
    return [part.strip() for part in _SENTENCE_SPLIT.split(text) if part and part.strip()]


def _citation_is_near(sentence: str, citation_text: str, paragraph: str) -> bool:
    """Whether this sentence is the one that carries the citation.

    A paragraph discussing three authorities must not tar all three with the
    treatment of one. "We follow Sharma. Ramesh is distinguishable." gives
    Sharma FOLLOWED and Ramesh DISTINGUISHED — never both to both.

    So: when the citation's text is locatable in the paragraph, only the
    sentence containing it qualifies. The paragraph-wide fallback applies
    solely when the citation cannot be located at all — a normalized citation
    that does not match the raw text, say — where a paragraph-level reading is
    the best available and is better than silently extracting nothing.
    """
    if not citation_text:
        return True
    folded_citation = citation_text.casefold().strip()
    if not folded_citation:
        return True
    if folded_citation in sentence.casefold():
        return True
    if folded_citation in paragraph.casefold():
        # The citation is in this paragraph but not in this sentence, so this
        # sentence is talking about some other authority.
        return False
    return True


def extract_treatment(paragraph_text: str, *, citation_text: str = "") -> ExtractedTreatment:
    """Read the treatment one paragraph gives one cited case.

    Returns `NEUTRAL` when nothing unambiguous fires, which is the common and
    correct outcome — most citations say nothing about standing.
    """
    sentences = split_sentences(paragraph_text)
    if not sentences:
        return NEUTRAL

    # When the citation cannot be located in the paragraph, any match found
    # here belongs to some other authority discussed alongside it. Reading the
    # paragraph as a whole is only safe when there is nothing else it could be
    # talking about — one sentence. Otherwise the honest answer is CITED.
    locatable = bool(citation_text) and citation_text.casefold().strip() in paragraph_text.casefold()
    if citation_text and not locatable and len(sentences) > 1:
        return NEUTRAL

    best: ExtractedTreatment | None = None
    for sentence in sentences:
        if not _citation_is_near(sentence, citation_text, paragraph_text):
            continue
        for rule in _RULES:
            if not rule.pattern.search(sentence):
                continue
            candidate = ExtractedTreatment(
                treatment=rule.treatment,
                rule_code=rule.code,
                confidence=rule.confidence,
                evidence_quote=sentence.strip()[:1200],
            )
            if rule.decisive:
                return candidate
            if best is None or _SEVERITY[candidate.treatment] > _SEVERITY[best.treatment]:
                best = candidate
    return best or NEUTRAL
