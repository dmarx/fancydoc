"""Pure attributed sequences: text and source maps share one representation."""
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID
from .model import (MaterialError, Interval, Fragment, MaterialRange, FragmentAddress,
                    CompositionAddress, CompositionRevision, TraceStep, Selection, integer)


class Resolver(Protocol):
    def fragment(self, id: UUID) -> Fragment: ...
    def composition(self, address: CompositionAddress) -> CompositionRevision: ...


@dataclass(frozen=True, slots=True)
class Run:
    material: MaterialRange
    # Sequence-local path distinguishes repeated downstream uses.
    occurrence: tuple[int, ...]
    lineage: tuple[TraceStep, ...] = ()

    def __post_init__(self):
        if not isinstance(self.material, MaterialRange) or type(self.occurrence) is not tuple or not self.occurrence or any(
            not integer(i) or i < 0 for i in self.occurrence
        ) or type(self.lineage) is not tuple or any(
            not isinstance(s, TraceStep) or len(s.interval) != len(self.material) for s in self.lineage
        ):
            raise MaterialError("invalid attributed run")

    def __len__(self):
        return len(self.material)

    def clip(self, start, end):
        return Run(self.material.clip(start, end), self.occurrence,
                   tuple(s.clip(start, end) for s in self.lineage))


@dataclass(frozen=True, slots=True)
class SourceSpan:
    output: Interval
    run: Run


@dataclass(frozen=True, slots=True)
class AttributedSequence:
    runs: tuple[Run, ...] = ()

    def __post_init__(self):
        if type(self.runs) is not tuple or any(not isinstance(r, Run) for r in self.runs):
            raise MaterialError("expected immutable attributed runs")
        if len({r.occurrence for r in self.runs}) != len(self.runs):
            raise MaterialError("sequence-local occurrences must be unique")

    def __len__(self):
        return sum(map(len, self.runs))

    def source_map(self):
        offset = 0
        spans = []
        for run in self.runs:
            spans.append(SourceSpan(Interval(offset, offset + len(run)), run))
            offset += len(run)
        return tuple(spans)

    def slice(self, start, end):
        if not (integer(start) and integer(end) and 0 <= start <= end <= len(self)):
            raise MaterialError("slice outside sequence")
        runs = []
        for span in self.source_map():
            a, b = max(start, span.output.start), min(end, span.output.end)
            if a < b:
                runs.append(span.run.clip(a - span.output.start, b - span.output.start))
        return AttributedSequence(tuple(runs))

    def __getitem__(self, item):
        if not isinstance(item, slice) or item.step not in (None, 1):
            raise MaterialError("use a contiguous slice without stride")
        return self.slice(0 if item.start is None else item.start,
                          len(self) if item.stop is None else item.stop)

    def __add__(self, other):
        return concat(self, other)

    def render(self, resolver: Resolver):
        cache = {}
        chunks = []
        for run in self.runs:
            material = run.material
            if material.fragment not in cache:
                f = resolver.fragment(material.fragment)
                if f.id != material.fragment:
                    raise MaterialError("resolver returned a different fragment")
                cache[f.id] = f.text
            text = cache[material.fragment]
            a, b = material.interval.start, material.interval.end
            if b > len(text):
                raise MaterialError("source interval outside fragment")
            chunks.append(text[a:b])
        return "".join(chunks)

    def trace(self, start, end):
        return self.slice(start, end).source_map()

    def occurrences(self, material: MaterialRange):
        result = []
        for span in self.source_map():
            run = span.run
            if run.material.fragment != material.fragment:
                continue
            a = max(run.material.interval.start, material.interval.start)
            b = min(run.material.interval.end, material.interval.end)
            if a < b:
                left = a - run.material.interval.start
                right = b - run.material.interval.start
                result.append(SourceSpan(Interval(span.output.start + left,
                                                  span.output.start + right),
                                         run.clip(left, right)))
        return tuple(result)


def concat(*sequences):
    return AttributedSequence(tuple(
        Run(run.material, (i,) + run.occurrence, run.lineage)
        for i, sequence in enumerate(sequences) for run in sequence.runs
    ))


def from_fragment(fragment: Fragment):
    if not fragment.text:
        return AttributedSequence()
    return AttributedSequence((Run(MaterialRange(fragment.id, Interval(0, len(fragment.text))),
                                   (0,)),))


def from_composition(revision: CompositionRevision):
    runs = []
    offset = 0
    for i, p in enumerate(revision.placements):
        end = offset + len(p.material)
        step = TraceStep(revision.address, p.id, Interval(offset, end))
        runs.append(Run(p.material, (i,), (step,) + p.lineage))
        offset = end
    return AttributedSequence(tuple(runs))


def resolve(address, resolver: Resolver):
    if isinstance(address, FragmentAddress):
        fragment = resolver.fragment(address.fragment)
        if fragment.id != address.fragment:
            raise MaterialError("resolver returned a different fragment")
        return from_fragment(fragment)
    if isinstance(address, CompositionAddress):
        revision = resolver.composition(address)
        if revision.address != address:
            raise MaterialError("resolver returned a different revision")
        return from_composition(revision)
    raise MaterialError("invalid material address")


def select(selection: Selection, resolver: Resolver):
    sequence = resolve(selection.target, resolver)
    return concat(*(sequence.slice(i.start, i.end) for i in selection.intervals))


def replace(sequence, start, end, replacement):
    # Validate the replaced interval, including a zero-width insertion.
    sequence.slice(start, end)
    return concat(sequence.slice(0, start), replacement, sequence.slice(end, len(sequence)))
