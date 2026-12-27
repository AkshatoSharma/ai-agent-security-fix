"""The Black Box: a hash-chained record of everything the assistant does."""

from .chain import BlackBox, check_chain, new_run_id, redact, redact_text

__all__ = ["BlackBox", "check_chain", "new_run_id", "redact", "redact_text"]
