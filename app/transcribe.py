"""Adapter לתמלול הקלטות. באב-טיפוס ההקלטות מגיעות כבר מתומללות, ולכן ה-adapter המדומה מחזיר את הטקסט."""
from typing import Protocol


class Transcriber(Protocol):
    def transcribe(self, message: dict) -> str:
        """מחזיר טקסט. זורק RateLimited / Rejected / Failed."""


class FakeTranscriber:
    def transcribe(self, message: dict) -> str:
        return message["text"]
