"""PII guard: Presidio analyzer + anonymizer with stable per-case placeholders (SPEC §10).

The placeholder → value mapping lives only in the ``PiiSession`` object (server memory)
and is never logged or persisted.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from functools import lru_cache

from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
from presidio_analyzer.nlp_engine import SpacyNlpEngine
from presidio_anonymizer import AnonymizerEngine
from presidio_anonymizer.entities import OperatorConfig

from app.pii.recognizers import PLACEHOLDER_PREFIX, build_recognizers

log = logging.getLogger(__name__)
ENTITIES = list(PLACEHOLDER_PREFIX)


class BlankSpacyNlpEngine(SpacyNlpEngine):
    """Tokeniser-only spaCy pipeline: no model download, no NER false positives on part names."""

    def __init__(self) -> None:
        super().__init__(models=[{"lang_code": "en", "model_name": "blank"}])

    def load(self) -> None:
        import spacy

        self.nlp = {"en": spacy.blank("en")}  # type: ignore[assignment]


@dataclass
class PiiSession:
    """Masks text for one case with stable placeholders like ``<BANK_ACCT_1>``."""

    guard: PiiGuard
    _forward: dict[tuple[str, str], str] = field(default_factory=dict)
    _counters: dict[str, int] = field(default_factory=dict)

    def placeholder(self, entity: str, value: str) -> str:
        key = (entity, value)
        if key not in self._forward:
            prefix = PLACEHOLDER_PREFIX.get(entity, entity)
            self._counters[prefix] = self._counters.get(prefix, 0) + 1
            self._forward[key] = f"<{prefix}_{self._counters[prefix]}>"
        return self._forward[key]

    def mask(self, text: str) -> str:
        return self.guard.mask(text, self)

    @property
    def masked_count(self) -> int:
        return len(self._forward)


class PiiGuard:
    def __init__(self, use_ner: bool = False) -> None:
        registry = RecognizerRegistry(supported_languages=["en"])
        for recognizer in build_recognizers():
            registry.add_recognizer(recognizer)
        nlp_engine: SpacyNlpEngine
        self.use_ner = False
        if use_ner:
            try:
                nlp_engine = SpacyNlpEngine(
                    models=[{"lang_code": "en", "model_name": "en_core_web_sm"}]
                )
                nlp_engine.load()
                from presidio_analyzer.predefined_recognizers import SpacyRecognizer

                registry.add_recognizer(SpacyRecognizer(supported_entities=["PERSON"]))
                self.use_ner = True
            except Exception:  # model missing: fall back to the context recogniser
                log.warning("PII_USE_NER=true but en_core_web_sm is unavailable; using regex only")
                nlp_engine = BlankSpacyNlpEngine()
                nlp_engine.load()
        else:
            nlp_engine = BlankSpacyNlpEngine()
            nlp_engine.load()
        self.analyzer = AnalyzerEngine(
            registry=registry, nlp_engine=nlp_engine, supported_languages=["en"]
        )
        self.anonymizer = AnonymizerEngine()  # type: ignore[no-untyped-call]

    @classmethod
    def create(cls, use_ner: bool | None = None) -> PiiGuard:
        if use_ner is None:
            from app.config import get_settings

            use_ner = get_settings().pii_use_ner
        return _cached_guard(use_ner)

    def session(self) -> PiiSession:
        return PiiSession(guard=self)

    def mask(self, text: str, session: PiiSession) -> str:
        if not text:
            return text
        results = self.analyzer.analyze(text=text, language="en", entities=ENTITIES)
        if not results:
            return text
        operators = {
            entity: OperatorConfig(
                "custom", {"lambda": (lambda v, e=entity: session.placeholder(e, v))}
            )
            for entity in ENTITIES
        }
        return self.anonymizer.anonymize(
            text=text,
            analyzer_results=results,  # type: ignore[arg-type]
            operators=operators,
        ).text


@lru_cache(maxsize=2)
def _cached_guard(use_ner: bool) -> PiiGuard:
    return PiiGuard(use_ner=use_ner)
