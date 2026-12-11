from __future__ import annotations
import logging

class EdaError(Exception):
    """An expected refusal or operational error, never a successful edit."""
    def __init__(self, code: str, message: str, **details):
        super().__init__(message)
        self.code, self.message, self.details = code, message, details

    def as_dict(self) -> dict:
        return {"ok": False, "error": {"code": self.code, "message": self.message,
                                      "details": self.details}}


def require(condition: bool, code: str, message: str, **details) -> None:
    if not condition:
        raise EdaError(code, message, **details)


def internal_error():
    logging.getLogger(__name__).exception("Unexpected command failure")
    return EdaError("INTERNAL_ERROR", "Unexpected command failure").as_dict()
