"""Custom Presidio recognisers for Indian PII (SPEC §10).

GSTIN is a business identifier and is deliberately NOT masked. The PAN pattern uses
word boundaries, so the PAN embedded inside a GSTIN is left alone.
"""

from __future__ import annotations

import re

from presidio_analyzer import EntityRecognizer, Pattern, PatternRecognizer, RecognizerResult
from presidio_analyzer.nlp_engine import NlpArtifacts

_STOP = r"(?:Tel|Phone|Mobile|Email|Fax|Total|Ltd|Pvt|Bank|GSTIN|Invoice|Date)\b"
_NAME = rf"(?!{_STOP})[A-Z][a-z]+(?:[ ](?!{_STOP})[A-Z][a-z]+){{0,3}}"


class GroupRegexRecognizer(EntityRecognizer):
    """Regex recogniser that reports only capture group 1 (lets us require context words)."""

    def __init__(self, entity: str, pattern: str, score: float, flags: int = 0) -> None:
        self._regex = re.compile(pattern, flags)
        self._score = score
        super().__init__(supported_entities=[entity], name=f"{entity}_group_recognizer")

    def load(self) -> None:  # nothing to load
        return None

    def analyze(
        self, text: str, entities: list[str], nlp_artifacts: NlpArtifacts | None = None
    ) -> list[RecognizerResult]:
        results = []
        for m in self._regex.finditer(text):
            start, end = m.span(1)
            results.append(RecognizerResult(self.supported_entities[0], start, end, self._score))
        return results


def build_recognizers() -> list[EntityRecognizer]:
    return [
        PatternRecognizer(
            supported_entity="IN_PAN",
            name="in_pan",
            patterns=[Pattern("pan", r"\b[A-Z]{5}\d{4}[A-Z]\b", 0.9)],
        ),
        PatternRecognizer(
            supported_entity="IN_IFSC",
            name="in_ifsc",
            patterns=[Pattern("ifsc", r"\b[A-Z]{4}0[A-Z0-9]{6}\b", 0.95)],
        ),
        GroupRegexRecognizer(
            "BANK_ACCOUNT",
            r"(?:A/c|Account|Acct)\.?\s*(?:No\.?|Number|#)?\s*[:\-]?\s*(\d{9,18})\b",
            0.95,
            re.IGNORECASE,
        ),
        PatternRecognizer(
            supported_entity="IN_PHONE",
            name="in_phone",
            patterns=[
                Pattern("in_mobile", r"(?<![\w])(?:\+91[\s\-]?|0)?[6-9]\d{9}\b", 0.85),
                Pattern("in_mobile_split", r"(?<![\w])\+91[\s\-]?[6-9]\d{4}[\s\-]\d{5}\b", 0.85),
            ],
        ),
        PatternRecognizer(
            supported_entity="EMAIL_ADDRESS",
            name="email",
            patterns=[
                Pattern("email", r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b", 0.95)
            ],
        ),
        # Personal names introduced by a context word. Same line only, and a colon is required
        # after words like "Signatory" so "Authorised Signatory" + next line is not a name.
        GroupRegexRecognizer(
            "PERSON",
            r"(?:(?:Contact|Attn|Signatory|Prepared by)[ \t]*:|Contact Person|(?:Mr|Ms|Mrs|Dr)\.)"
            rf"[ \t]*({_NAME})",
            0.8,
        ),
    ]


_STOP = r"(?:Tel|Phone|Mobile|Email|Fax|Total|Ltd|Pvt|Bank|GSTIN|Invoice|Date)\b"
_NAME = rf"(?!{_STOP})[A-Z][a-z]+(?:[ ](?!{_STOP})[A-Z][a-z]+){{0,3}}"


PLACEHOLDER_PREFIX = {
    "IN_PAN": "PAN",
    "IN_IFSC": "IFSC",
    "BANK_ACCOUNT": "BANK_ACCT",
    "IN_PHONE": "PHONE",
    "EMAIL_ADDRESS": "EMAIL",
    "PERSON": "PERSON",
}
