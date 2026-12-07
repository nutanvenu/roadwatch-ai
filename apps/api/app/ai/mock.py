import hashlib
import re

from .base import AnalysisInput, AnalysisOutput

_PLATE_ALPHABET = "ABCDEFGHJKLMNPRSTVWXYZ"
_DIGITS = "0123456789"
_FALLBACK = "other_unknown"


def _seed(value: str) -> bytes:
    return hashlib.sha256(value.encode()).digest()


class MockProvider:
    """Deterministic, offline provider for local development and tests.

    It performs keyword-based classification over the configured taxonomy and produces
    synthetic plate-like strings prefixed with "SYN" derived from the image hash. It never
    reads real plates and never performs any owner lookup.
    """

    provider_name = "mock"
    model_version = "mock-1.0.0"
    prompt_version = "mock-prompt-v1"
    taxonomy_version = "v1"

    def __init__(self, model_name: str) -> None:
        self.model_name = model_name

    async def analyze(self, payload: AnalysisInput) -> AnalysisOutput:
        text = payload.description.lower()
        words = set(re.findall(r"[a-z]+", text))
        scores: dict[str, int] = {}
        matched: dict[str, list[str]] = {}
        for entry in payload.taxonomy:
            hits = [kw for kw in entry.keywords if (kw in words if " " not in kw else kw in text)]
            if hits:
                scores[entry.key] = len(hits)
                matched[entry.key] = hits
        flags: list[str] = []
        if scores:
            best = sorted(scores.items(), key=lambda item: (-item[1], item[0]))[0][0]
            ranked = sorted(scores.values(), reverse=True)
            margin = ranked[0] - (ranked[1] if len(ranked) > 1 else 0)
            jitter = _seed(payload.description)[0] / 255 * 0.06
            confidence = min(0.93, 0.55 + 0.12 * ranked[0] + 0.05 * margin + jitter)
            if len(ranked) > 1 and margin == 0:
                flags.append("multiple_categories_plausible")
            label = next(e.label for e in payload.taxonomy if e.key == best)
            rationale = (
                f"Description mentions {', '.join(sorted(matched[best]))}, which is consistent "
                f"with '{label}'. This is a suggestion only and needs human review."
            )
        else:
            best = _FALLBACK
            confidence = 0.3
            flags.append("no_category_keywords")
            rationale = "No configured category keywords were found; human classification needed."
        if payload.reporter_category and payload.reporter_category != best:
            flags.append("differs_from_reporter_category")

        plates = []
        for image in payload.images:
            seed = _seed(image.sha256)
            letters = "".join(_PLATE_ALPHABET[b % len(_PLATE_ALPHABET)] for b in seed[:1])
            digits = "".join(_DIGITS[b % 10] for b in seed[1:4])
            plate_conf = round(0.4 + (seed[4] / 255) * 0.35, 2)
            x, y = round(seed[5] / 255 * 0.5, 2), round(seed[6] / 255 * 0.5, 2)
            plates.append(
                {
                    "text": f"SYN{letters}{digits}",
                    "confidence": plate_conf,
                    "bbox": [x, y, round(x + 0.2, 2), round(y + 0.1, 2)],
                    "synthetic": True,
                }
            )
            if plate_conf < 0.6:
                flags.append("plate_low_confidence")
        if not payload.images:
            flags.append("no_image_evidence")

        image_usable = any(img.width >= 320 and img.height >= 240 for img in payload.images)
        description_sufficient = len(payload.description.strip()) >= 30
        quality_flags = []
        if payload.images and not image_usable:
            quality_flags.append("image_resolution_low")
        if not payload.location_present:
            quality_flags.append("location_missing")
        if not description_sufficient:
            quality_flags.append("description_brief")
        if confidence < 0.6:
            flags.append("low_confidence")
        return AnalysisOutput(
            category=best,
            confidence=round(confidence, 2),
            rationale=rationale,
            uncertainty_flags=sorted(set(flags)),
            plate_candidates=plates,
            evidence_quality={
                "image_usable": image_usable,
                "location_present": payload.location_present,
                "description_sufficient": description_sufficient,
                "flags": quality_flags,
            },
        )
