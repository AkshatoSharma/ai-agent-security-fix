"""Lead Shield: clean Contact-sales form entries before a model reads them."""

from .demo import demo, make_entries
from .shield import check, clean

__all__ = ["check", "clean", "demo", "make_entries"]
