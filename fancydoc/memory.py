"""Reference in-memory persistence with atomic expected-revision writes."""
from threading import RLock
from .model import UnavailableMaterial, CompositionAddress, CompositionRevision
from .validation import validate_change
from .edit import MaterialChange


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
