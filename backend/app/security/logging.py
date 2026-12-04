"""Strip credentials from log records."""

import logging
import re

_PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
    re.DOTALL,
)
_ASSIGNMENT = re.compile(
    r"(?i)\b(api_secret|password|authorization|private_key|privateKey|openai_api_key|gemini_api_key|grok_api_key|x-goog-api-key)\b(\s*[:=]\s*)(\S+)"
)


def redact(text: str) -> str:
    cleaned = _PRIVATE_KEY.sub("[redacted-private-key]", text)
    return _ASSIGNMENT.sub(r"\1\2[redacted]", cleaned)


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(redact(arg) if isinstance(arg, str) else arg for arg in record.args)
        return True


def configure_logging(level: str) -> None:
    logging.basicConfig(level=getattr(logging, level.upper(), logging.INFO), format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger().addFilter(RedactingFilter())
