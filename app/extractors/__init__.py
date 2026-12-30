from ..config import Settings


def get_extractor(settings: Settings):
    if settings.extractor == "claude":
        from .claude import ClaudeExtractor

        return ClaudeExtractor(settings.model, settings.effort)
    if settings.extractor == "offline":
        from .offline import OfflineExtractor

        return OfflineExtractor()
    if settings.extractor == "recorded":
        from .recorded import RecordedExtractor

        return RecordedExtractor()
    raise ValueError(f"EXTRACTOR לא מוכר: {settings.extractor}")
