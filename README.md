# FancyDoc — experimental draft

**Status: set aside.** This repository is an earlier experimental draft, not a dependency or active implementation target. Immediate material requirements are being implemented directly in [Simple Substrate](https://github.com/dmarx/simple-substrate). The historical experiment is retained for reference; extraction can be reconsidered later.


Experimental, dependency-free Python library for **addressable, attributed,
compositional text**. Material identity is independent of its organization.
The project originates in the attributed text experiment in
[Luria Substrate](https://github.com/dmarx/luria-substrate/blob/9ec678caaf147fa4e20f800e3269ad236cb091f9/docs/native-text.md).

## Quick start

Python 3.11 or newer; from this checkout:

```python
from uuid import uuid4
from fancydoc import Fragment, MemoryStore, from_fragment, materialize, resolve

a = Fragment.introduce("Knowledge", "Alice")
b = Fragment.introduce(" evolves.", "Bob")
store = MemoryStore()
sequence = from_fragment(a) + from_fragment(b)
address = store.apply(materialize(sequence, uuid4(), new_fragments=(a, b)))
original = resolve(address, store)
print(original.render(store))             # Knowledge evolves.
print(original[3:12].render(store))       # wledge ev
print(original[3:12].source_map())        # exact material and occurrence origins
```

Run tests with `python -m unittest discover -s tests -v`.

## Scope

The first experiment implements immutable fragment identity, attributed runs,
flat revisioned compositions, exact selections, compositional source maps,
local edit proposals, conservative reanchoring and a reference memory store.
The core does not import a database or Luria. Host-owned annotations can
target the exact Selection values. No authenticated attribution, inferred
semantic equivalence, live transclusion or independent transaction service.

See [architecture and requirements](docs/design.md) for contracts, limitations
and next experiments. API and wire formats are not yet stable.

## SQLite persistence experiment

`from fancydoc.sqlite import SQLiteStore` provides durable normalized relational
storage with the same material contracts. See [SQLite adapter](docs/sqlite.md)
for host transaction integration and limitations.

## Portable material bundles

`fancydoc.bundle` exports and loads exact material closures as read-only resolvers.
See [portable bundles](docs/bundles.md) for closure, partial-transfer and history boundaries.
