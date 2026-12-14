"""Reference in-memory persistence with atomic expected-revision writes."""
from threading import RLock
from .model import (Conflict, MaterialError, UnavailableMaterial, CompositionAddress,
                    CompositionRevision)
from .edit import MaterialChange


def validate_change(change, fragment, composition, previous_placement, head):
    """Validate immutable descriptors and exact trace correspondence using a host snapshot."""
    if head(change.composition) != change.expected_revision:
        raise Conflict("stale composition revision")
    introduced = {f.id: f for f in change.new_fragments}
    for f in introduced.values():
        try:
            prior = fragment(f.id)
        except UnavailableMaterial:
            continue
        if prior != f:
            raise Conflict("immutable fragment identity collision")
    for p in change.placements:
        source = introduced.get(p.material.fragment)
        if source is None:
            source = fragment(p.material.fragment)
        if p.material.interval.end > len(source.text):
            raise MaterialError("placement outside fragment")
        old = previous_placement(change.composition, p.id)
        if old is not None and old != p:
            raise Conflict("retained occurrence descriptor changed")
        # Verify every claimed intermediate interval refers to an actual,
        # historically committed occurrence of exactly the same leaf range.
        for step in p.lineage:
            revision = composition(step.address)
            offset = 0
            matched = False
            for ancestor in revision.placements:
                end = offset + len(ancestor.material)
                if ancestor.id == step.placement:
                    if not (offset <= step.interval.start < step.interval.end <= end):
                        raise MaterialError("lineage interval outside occurrence")
                    if ancestor.material.clip(step.interval.start - offset, step.interval.end - offset) != p.material:
                        raise MaterialError("lineage does not match leaf material")
                    matched = True
                    break
                offset = end
            if not matched:
                raise MaterialError("lineage occurrence unavailable")


class MemoryStore:
    def __init__(self):
        self._fragments = {}
        self._revisions = {}
        self._heads = {}
        self._placements = {}
        self._lock = RLock()

    def fragment(self, id):
        with self._lock:
            try:
                return self._fragments[id]
            except KeyError:
                raise UnavailableMaterial(f"fragment unavailable: {id}") from None

    def composition(self, address):
        with self._lock:
            try:
                return self._revisions[address]
            except KeyError:
                raise UnavailableMaterial(f"revision unavailable: {address}") from None

    def head(self, id):
        with self._lock:
            return self._heads.get(id)

    def current(self, id):
        with self._lock:
            number = self.head(id)
            if number is None:
                raise UnavailableMaterial(f"composition unavailable: {id}")
            return self.composition(CompositionAddress(id, number))

    def apply(self, change: MaterialChange):
        with self._lock:
            validate_change(change, self.fragment, self.composition,
                            lambda c, p: self._placements.get((c, p)), self.head)
            revision = CompositionRevision(change.address, change.placements)
            self._fragments.update((f.id, f) for f in change.new_fragments)
            self._revisions[revision.address] = revision
            self._placements.update(((change.composition, p.id), p) for p in change.placements)
            self._heads[change.composition] = revision.address.revision
            return revision.address
