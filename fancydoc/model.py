"""Immutable material values. Coordinates are half-open Unicode code points."""
from dataclasses import dataclass
from uuid import UUID, uuid4


class MaterialError(ValueError):
    """Invalid material or address."""


class UnavailableMaterial(MaterialError):
    """An exact requested identity or revision is unavailable."""


class Conflict(MaterialError):
    """Immutable identity collision or stale expected revision."""


def identity(value):
    if not isinstance(value, UUID):
        raise MaterialError("identity must be a UUID")


def integer(value):
    return type(value) is int


def text_value(value):
    if not isinstance(value, str) or "\x00" in value or any(
        0xD800 <= ord(c) <= 0xDFFF for c in value
    ):
        raise MaterialError("expected Unicode text without NUL or lone surrogates")


@dataclass(frozen=True, slots=True)
class Interval:
    start: int
    end: int

    def __post_init__(self):
        if not (integer(self.start) and integer(self.end) and 0 <= self.start < self.end):
            raise MaterialError("expected nonempty half-open interval")

    def __len__(self):
        return self.end - self.start


@dataclass(frozen=True, slots=True)
class Fragment:
    id: UUID
    text: str
    authors: tuple[str, ...]
    source: str | None = None

    def __post_init__(self):
        identity(self.id)
        text_value(self.text)
        if type(self.authors) is not tuple or not self.authors or any(
            not isinstance(a, str) or not a.strip() for a in self.authors
        ):
            raise MaterialError("fragment requires an immutable nonempty attribution")
        if self.source is not None and not isinstance(self.source, str):
            raise MaterialError("source locator must be a string or None")

    @classmethod
    def introduce(cls, text, authors, *, source=None, id=None):
        authors = (authors,) if isinstance(authors, str) else tuple(authors)
        return cls(uuid4() if id is None else id, text, authors, source)


@dataclass(frozen=True, slots=True)
class MaterialRange:
    fragment: UUID
    interval: Interval

    def __post_init__(self):
        identity(self.fragment)
        if not isinstance(self.interval, Interval):
            raise MaterialError("expected material interval")

    def __len__(self):
        return len(self.interval)

    def clip(self, start, end):
        if not (integer(start) and integer(end) and 0 <= start < end <= len(self)):
            raise MaterialError("invalid relative slice")
        return MaterialRange(self.fragment, Interval(
            self.interval.start + start, self.interval.start + end))


@dataclass(frozen=True, slots=True)
class FragmentAddress:
    fragment: UUID

    def __post_init__(self):
        identity(self.fragment)


@dataclass(frozen=True, slots=True)
class CompositionAddress:
    composition: UUID
    revision: int

    def __post_init__(self):
        identity(self.composition)
        if not integer(self.revision) or self.revision < 1:
            raise MaterialError("revision must be a positive integer")


Address = FragmentAddress | CompositionAddress


@dataclass(frozen=True, slots=True)
class TraceStep:
    """An exact interval in an intermediate persistent occurrence."""
    address: CompositionAddress
    placement: UUID
    interval: Interval

    def __post_init__(self):
        if not isinstance(self.address, CompositionAddress) or not isinstance(self.interval, Interval):
            raise MaterialError("invalid trace step")
        identity(self.placement)

    def clip(self, start, end):
        if not (0 <= start < end <= len(self.interval)):
            raise MaterialError("invalid trace slice")
        return TraceStep(self.address, self.placement, Interval(
            self.interval.start + start, self.interval.start + end))


@dataclass(frozen=True, slots=True)
class Placement:
    id: UUID
    material: MaterialRange
    lineage: tuple[TraceStep, ...] = ()

    def __post_init__(self):
        identity(self.id)
        if not isinstance(self.material, MaterialRange) or type(self.lineage) is not tuple or any(
            not isinstance(s, TraceStep) or len(s.interval) != len(self.material)
            for s in self.lineage
        ):
            raise MaterialError("invalid placement or lineage")

    @classmethod
    def place(cls, material, *, id=None, lineage=()):
        return cls(uuid4() if id is None else id, material, tuple(lineage))


@dataclass(frozen=True, slots=True)
class CompositionRevision:
    address: CompositionAddress
    placements: tuple[Placement, ...]

    def __post_init__(self):
        if not isinstance(self.address, CompositionAddress) or type(self.placements) is not tuple or any(
            not isinstance(p, Placement) for p in self.placements
        ):
            raise MaterialError("invalid composition revision")
        if len({p.id for p in self.placements}) != len(self.placements):
            raise MaterialError("duplicate occurrence identity")

    def __len__(self):
        return sum(len(p.material) for p in self.placements)


@dataclass(frozen=True, slots=True)
class Selection:
    target: Address
    intervals: tuple[Interval, ...]

    def __post_init__(self):
        if not isinstance(self.target, (FragmentAddress, CompositionAddress)) or type(self.intervals) is not tuple or not self.intervals:
            raise MaterialError("selection requires an exact target and nonempty intervals")
        end = 0
        for interval in self.intervals:
            if not isinstance(interval, Interval) or interval.start < end:
                raise MaterialError("selection intervals must be ordered and nonoverlapping")
            end = interval.end
