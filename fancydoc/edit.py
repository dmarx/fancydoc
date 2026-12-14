"""Compute proposed edits without mutating a store."""
from dataclasses import dataclass
from typing import Callable
from uuid import UUID, uuid4
from .model import (CompositionRevision, CompositionAddress, Fragment, Interval, MaterialError,
                    Placement, Selection, identity, integer)
from .sequence import AttributedSequence


@dataclass(frozen=True, slots=True)
class MaterialChange:
    composition: UUID
    expected_revision: int | None
    new_fragments: tuple[Fragment, ...]
    placements: tuple[Placement, ...]

    def __post_init__(self):
        identity(self.composition)
        if self.expected_revision is not None and (
            not integer(self.expected_revision) or self.expected_revision < 1
        ):
            raise MaterialError("invalid expected revision")
        if type(self.new_fragments) is not tuple or any(not isinstance(f, Fragment) for f in self.new_fragments):
            raise MaterialError("expected immutable fragment tuple")
        if len({f.id for f in self.new_fragments}) != len(self.new_fragments):
            raise MaterialError("duplicate fragment in change")
        CompositionRevision(self.address, self.placements)

    @property
    def address(self):
        return CompositionAddress(self.composition, (self.expected_revision or 0) + 1)


def materialize(sequence: AttributedSequence, composition: UUID, *,
                expected_revision=None, new_fragments=(), allocate: Callable[[], UUID] = uuid4):
    """Create fresh persistent occurrences, retaining intermediate trace steps."""
    return MaterialChange(composition, expected_revision, tuple(new_fragments),
                          tuple(Placement(allocate(), r.material, r.lineage) for r in sequence.runs))


def replace_range(base: CompositionRevision, start: int, end: int,
                  replacement: AttributedSequence, *, new_fragments=(),
                  allocate: Callable[[], UUID] = uuid4):
    """Whole untouched placements keep IDs; partial slices and inserts get new IDs."""
    if not (integer(start) and integer(end) and 0 <= start <= end <= len(base)):
        raise MaterialError("replacement outside composition")
    if start == end and not replacement.runs:
        raise MaterialError("empty edit")
    before, after = [], []
    offset = 0
    for p in base.placements:
        stop = offset + len(p.material)
        def partial(a, b):
            return Placement(allocate(), p.material.clip(a, b),
                             tuple(s.clip(a, b) for s in p.lineage))
        if stop <= start:
            before.append(p)
        elif offset < start:
            before.append(partial(0, start - offset))
        if offset >= end:
            after.append(p)
        elif end < stop:
            after.append(partial(end - offset, stop - offset))
        offset = stop
    middle = [Placement(allocate(), r.material, r.lineage) for r in replacement.runs]
    return MaterialChange(base.address.composition, base.address.revision,
                          tuple(new_fragments), tuple(before + middle + after))


@dataclass(frozen=True, slots=True)
class ReanchorResult:
    status: str
    selection: Selection | None
    reason: str | None = None


def reanchor(selection: Selection, old: CompositionRevision, new: CompositionRevision):
    """Exact correspondence only; no fuzzy or semantic inference."""
    if selection.target != old.address or old.address.composition != new.address.composition:
        raise MaterialError("reanchor requires revisions of the selected composition")
    if selection.intervals[-1].end > len(old):
        raise MaterialError("selection outside old revision")
    def positions(revision):
        out = {}
        offset = 0
        for p in revision.placements:
            out[p.id] = (p, offset)
            offset += len(p.material)
        return out
    previous, current = positions(old), positions(new)
    result = []
    for interval in selection.intervals:
        local = []
        for id, (p, offset) in previous.items():
            a = max(interval.start, offset)
            b = min(interval.end, offset + len(p.material))
            if a >= b:
                continue
            if id not in current or current[id][0] != p:
                return ReanchorResult("unmapped", None, "selected occurrence removed, split or changed")
            new_offset = current[id][1]
            a, b = a - offset + new_offset, b - offset + new_offset
            if (local and a < local[-1].end) or (not local and result and a < result[-1].end):
                return ReanchorResult("unmapped", None, "selected occurrences changed relative order")
            if local and local[-1].end == a:
                local[-1] = Interval(local[-1].start, b)
            else:
                local.append(Interval(a, b))
        result.extend(local)
    return ReanchorResult("exact", Selection(new.address, tuple(result)))
