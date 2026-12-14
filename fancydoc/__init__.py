"""FancyDoc: attributed textual material independent of its storage."""
from .model import (
    MaterialError, UnavailableMaterial, Conflict, Interval, Fragment, MaterialRange,
    FragmentAddress, CompositionAddress, TraceStep, Placement, CompositionRevision, Selection,
)
from .sequence import (
    Resolver, Run, SourceSpan, AttributedSequence, concat, from_fragment,
    from_composition, resolve, select, replace,
)
from .edit import MaterialChange, materialize, replace_range, reanchor, ReanchorResult
from .memory import MemoryStore

__all__ = [
    "MaterialError", "UnavailableMaterial", "Conflict", "Interval", "Fragment", "MaterialRange",
    "FragmentAddress", "CompositionAddress", "TraceStep", "Placement", "CompositionRevision",
    "Selection", "Resolver", "Run", "SourceSpan", "AttributedSequence", "concat", "from_fragment",
    "from_composition", "resolve", "select", "replace", "MaterialChange", "materialize",
    "replace_range", "reanchor", "ReanchorResult", "MemoryStore",
]
