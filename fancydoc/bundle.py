"""Portable, read-only closures of exact material addresses.

The wire format transports supplied immutable identities, never invents
missing history, and does not authorize editing a partially known record.
"""
from dataclasses import dataclass, field
import json
from types import MappingProxyType
from uuid import UUID

from .model import (
    CompositionAddress, CompositionRevision, Conflict, Fragment, FragmentAddress,
    Interval, MaterialError, MaterialRange, Placement, Selection, TraceStep,
    UnavailableMaterial,
)

FORMAT = "fancydoc-material-bundle-v1"
COORDINATES = "unicode-code-point-half-open"
Address = FragmentAddress | CompositionAddress
Root = Address | Selection


def _address_key(a):
    if isinstance(a, FragmentAddress):
        return (0, a.fragment.hex, 0)
    if isinstance(a, CompositionAddress):
        return (1, a.composition.hex, a.revision)
    raise MaterialError("expected exact material address")


def _target(root):
    return root.target if isinstance(root, Selection) else root


def _index(values, key, kind):
    result = {}
    for value in values:
        k = key(value)
        if k in result:
            if result[k] != value:
                raise Conflict(f"conflicting immutable {kind}: {k}")
            raise MaterialError(f"duplicate {kind}: {k}")
        result[k] = value
    return result


def _merge(values, key, kind):
    result = {}
    for value in values:
        k = key(value)
        if k in result and result[k] != value:
            raise Conflict(f"conflicting immutable {kind}: {k}")
        result[k] = value
    return tuple(result.values())


@dataclass(frozen=True, slots=True)
class MaterialBundle:
    """Immutable read-only resolver, with explicit missing exact addresses."""
    roots: tuple[Root, ...]
    fragments: tuple[Fragment, ...]
    compositions: tuple[CompositionRevision, ...]
    external: tuple[Address, ...] = field(init=False)
    _fragments: object = field(init=False, repr=False, compare=False, hash=False)
    _compositions: object = field(init=False, repr=False, compare=False, hash=False)

    def __post_init__(self):
        if type(self.roots) is not tuple or not self.roots or any(
            not isinstance(r, (FragmentAddress, CompositionAddress, Selection)) for r in self.roots
        ):
            raise MaterialError("bundle needs immutable exact roots")
        if type(self.fragments) is not tuple or any(not isinstance(f, Fragment) for f in self.fragments):
            raise MaterialError("invalid fragment inventory")
        if type(self.compositions) is not tuple or any(
            not isinstance(c, CompositionRevision) for c in self.compositions
        ):
            raise MaterialError("invalid composition inventory")
        fs = _index(self.fragments, lambda f: f.id, "fragment")
        cs = _index(self.compositions, lambda c: c.address, "revision")
        object.__setattr__(self, "fragments", tuple(sorted(fs.values(), key=lambda f: f.id.hex)))
        object.__setattr__(self, "compositions", tuple(sorted(cs.values(), key=lambda c: _address_key(c.address))))
        object.__setattr__(self, "_fragments", MappingProxyType(fs))
        object.__setattr__(self, "_compositions", MappingProxyType(cs))
        missing = set()

        def lookup(address):
            if isinstance(address, FragmentAddress):
                value = fs.get(address.fragment)
            elif isinstance(address, CompositionAddress):
                value = cs.get(address)
            else:
                raise MaterialError("invalid material address")
            if value is None:
                missing.add(address)
            return value

        for root in self.roots:
            value = lookup(_target(root))
            if value is not None and isinstance(root, Selection):
                size = len(value.text) if isinstance(value, Fragment) else len(value)
                if root.intervals[-1].end > size:
                    raise MaterialError("root selection outside material")

        # Check immutable occurrence consistency even across nonadjacent
        # revisions; a partial bundle is not evidence of full history.
        seen = {}
        positions = {}
        dependencies = {a: set() for a in cs}
        for address, revision in cs.items():
            offset = 0
            for p in revision.placements:
                k = address.composition, p.id
                if k in seen and seen[k] != p:
                    raise Conflict("retained occurrence descriptor changed across bundled revisions")
                seen[k] = p
                positions[address, p.id] = (p, offset)
                offset += len(p.material)
                fragment = lookup(FragmentAddress(p.material.fragment))
                if fragment is not None and p.material.interval.end > len(fragment.text):
                    raise MaterialError("placement outside fragment")

        for address, revision in cs.items():
            for p in revision.placements:
                for step in p.lineage:
                    ancestor = lookup(step.address)
                    if ancestor is None:
                        continue
                    dependencies[address].add(step.address)
                    item = positions.get((step.address, step.placement))
                    if item is None:
                        raise MaterialError("lineage occurrence unavailable in bundled revision")
                    old, offset = item
                    a, b = step.interval.start - offset, step.interval.end - offset
                    if not (0 <= a < b <= len(old.material)) or old.material.clip(a,b) != p.material:
                        raise MaterialError("lineage does not match exact leaf material")

        # Committed trace steps point to already-existing revisions. A cycle
        # among supplied revision references cannot arise from legal commits.
        reverse = {a: [] for a in cs}
        counts = {a: len(ds) for a, ds in dependencies.items()}
        for a, ds in dependencies.items():
            for d in ds:
                reverse[d].append(a)
        ready = [a for a, count in counts.items() if count == 0]
        visited = 0
        while ready:
            a = ready.pop()
            visited += 1
            for consumer in reverse[a]:
                counts[consumer] -= 1
                if counts[consumer] == 0:
                    ready.append(consumer)
        if visited != len(cs):
            raise MaterialError("cyclic bundled revision lineage")
        object.__setattr__(self, "external", tuple(sorted(missing, key=_address_key)))

    @property
    def complete(self):
        """Complete for declared material and trace references, not full history."""
        return not self.external

    def fragment(self, id):
        try:
            return self._fragments[id]
        except KeyError:
            raise UnavailableMaterial(f"fragment unavailable in bundle: {id}") from None

    def composition(self, address):
        try:
            return self._compositions[address]
        except KeyError:
            raise UnavailableMaterial(f"revision unavailable in bundle: {address}") from None

    def merge(self, other):
        """Combine immutable inventories; revalidate references and conflicts."""
        return MaterialBundle(
            tuple(dict.fromkeys(self.roots + other.roots)),
            _merge(self.fragments + other.fragments, lambda f: f.id, "fragment"),
            _merge(self.compositions + other.compositions, lambda c: c.address, "revision"),
        )


def export_bundle(resolver, roots, *, allow_partial=False):
    """Collect entire exact target revisions and transitive declared trace references.

    A selection root includes its whole target revision, not a redacted excerpt.
    Unrelated history is not traversed. Only explicit unavailability can produce
    an external reference; invalid data and unexpected backend errors propagate.
    """
    roots = tuple(roots)
    fs, cs, visited = {}, {}, set()
    pending = [_target(r) for r in roots]
    while pending:
        address = pending.pop()
        _address_key(address)
        if address in visited:
            continue
        visited.add(address)
        try:
            if isinstance(address, FragmentAddress):
                f = resolver.fragment(address.fragment)
                if not isinstance(f, Fragment) or f.id != address.fragment:
                    raise MaterialError("resolver returned a different fragment")
                fs[f.id] = f
            else:
                c = resolver.composition(address)
                if not isinstance(c, CompositionRevision) or c.address != address:
                    raise MaterialError("resolver returned a different revision")
                cs[c.address] = c
                for p in c.placements:
                    pending.append(FragmentAddress(p.material.fragment))
                    pending.extend(s.address for s in p.lineage)
        except UnavailableMaterial:
            if not allow_partial:
                raise
    result = MaterialBundle(roots, tuple(fs.values()), tuple(cs.values()))
    if not allow_partial and not result.complete:
        raise UnavailableMaterial("bundle closure is incomplete")
    return result


def _wire_address(a):
    if isinstance(a, FragmentAddress):
        return ["fragment", str(a.fragment)]
    return ["composition", str(a.composition), a.revision]


def _wire_root(r):
    if isinstance(r, Selection):
        return ["selection", _wire_address(r.target),
                [[i.start, i.end] for i in r.intervals]]
    return _wire_address(r)


def _wire_placement(p):
    return {"id": str(p.id), "fragment": str(p.material.fragment),
            "range": [p.material.interval.start, p.material.interval.end],
            "lineage": [[_wire_address(s.address), str(s.placement),
                         [s.interval.start, s.interval.end]] for s in p.lineage]}


def dumps(bundle):
    """Deterministic ASCII JSON bytes. This is not a signature or trust proof."""
    payload = {
        "format": FORMAT, "coordinates": COORDINATES,
        "roots": [_wire_root(r) for r in bundle.roots],
        "fragments": [{"id": str(f.id), "text": f.text, "authors": list(f.authors),
                       "source": f.source} for f in bundle.fragments],
        "compositions": [{"address": _wire_address(c.address),
                          "placements": [_wire_placement(p) for p in c.placements]}
                         for c in bundle.compositions],
        "external": [_wire_address(a) for a in bundle.external],
    }
    return (json.dumps(payload, ensure_ascii=True, sort_keys=True,
                       separators=(",", ":"), allow_nan=False) + "\n").encode("ascii")


def _array(value, length=None):
    if type(value) is not list or (length is not None and len(value) != length):
        raise MaterialError("invalid bundle array")
    return value


def _object(value, keys):
    if type(value) is not dict or value.keys() != set(keys.split()):
        raise MaterialError("invalid bundle object fields")
    return value


def _uuid(value):
    if type(value) is not str:
        raise MaterialError("invalid UUID encoding")
    try:
        result = UUID(value)
    except ValueError as exc:
        raise MaterialError("invalid UUID encoding") from exc
    if str(result) != value:
        raise MaterialError("noncanonical UUID encoding")
    return result


def _interval(value):
    return Interval(*_array(value, 2))


def _read_address(value):
    a = _array(value)
    if len(a) == 2 and a[0] == "fragment":
        return FragmentAddress(_uuid(a[1]))
    if len(a) == 3 and a[0] == "composition":
        return CompositionAddress(_uuid(a[1]), a[2])
    raise MaterialError("invalid bundle address")


def _composition_address(value):
    a = _read_address(value)
    if not isinstance(a, CompositionAddress):
        raise MaterialError("expected composition address")
    return a


def _read_root(value):
    a = _array(value)
    if len(a) == 3 and a[0] == "selection":
        return Selection(_read_address(a[1]), tuple(_interval(i) for i in _array(a[2])))
    return _read_address(a)


def _read_fragment(value):
    f = _object(value, "id text authors source")
    return Fragment(_uuid(f["id"]), f["text"], tuple(_array(f["authors"])), f["source"])


def _read_step(value):
    a, p, r = _array(value, 3)
    return TraceStep(_composition_address(a), _uuid(p), _interval(r))


def _read_placement(value):
    p = _object(value, "id fragment range lineage")
    return Placement(_uuid(p["id"]), MaterialRange(_uuid(p["fragment"]), _interval(p["range"])),
                     tuple(_read_step(s) for s in _array(p["lineage"])))


def _read_revision(value):
    c = _object(value, "address placements")
    return CompositionRevision(_composition_address(c["address"]),
                               tuple(_read_placement(p) for p in _array(c["placements"])))


def _pairs(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise MaterialError(f"duplicate JSON field: {k}")
        result[k] = v
    return result


def _constant(value):
    raise MaterialError(f"non-JSON constant: {value}")


def loads(data, *, allow_partial=False):
    """Decode and verify a portable bundle; partial closure requires opt-in."""
    try:
        payload = json.loads(data, object_pairs_hook=_pairs, parse_constant=_constant)
    except (UnicodeError, json.JSONDecodeError, TypeError, RecursionError) as exc:
        raise MaterialError("invalid bundle JSON") from exc
    p = _object(payload, "format coordinates roots fragments compositions external")
    if p["format"] != FORMAT or p["coordinates"] != COORDINATES:
        raise MaterialError("unsupported material bundle format or coordinates")
    result = MaterialBundle(
        tuple(_read_root(r) for r in _array(p["roots"])),
        tuple(_read_fragment(f) for f in _array(p["fragments"])),
        tuple(_read_revision(c) for c in _array(p["compositions"])),
    )
    declared = tuple(_read_address(a) for a in _array(p["external"]))
    if len(set(declared)) != len(declared) or set(declared) != set(result.external):
        raise MaterialError("declared external references differ from actual missing material")
    if not result.complete and not allow_partial:
        raise UnavailableMaterial("bundle closure is incomplete")
    return result
