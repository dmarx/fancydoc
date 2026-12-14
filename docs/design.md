# FancyDoc — initial design experiment

Status: implementation pilot, not a stabilized API or a claim of full
Substrate compatibility. Source baseline: Substrate 9ec678c, native head 127.
The first independent vertical slice is intentionally narrow.

## Goals and contracts

- MAT-001–013: immutable UUID fragment identity, asserted original authorship
  and locator; distinct introductions even when bytes match; repeated
  material with distinct composition-scoped occurrence identities; immutable
  flat composition revisions. Retained or restored placement IDs retain
  their exact immutable descriptors, including lineage. Empty material and
  compositions are valid.
- MAT-014–029: pinned contiguous/discontinuous selections, zero-based
  half-open Unicode code-point coordinates, exact leaf and occurrence
  correspondence, slicing, concatenation and reverse lookup. A run stores
  its material range, a sequence-local occurrence path and revision-pinned
  intermediate trace steps. Both text and source spans derive from runs.
  Trace output offsets are relative to the selected sequence; reverse
  occurrence offsets refer to the input sequence. No silent normalization.
- MAT-030–036: pure edits yield change proposals; retained whole placements
  keep identity, split and inserted placements receive new IDs. Host owns
  authoritative commits. Memory store validates the complete candidate under
  a lock before publishing; it uses per-composition expected revisions.
- MAT-037–044: selection targets support overlapping independently authored
  annotations. Exact reanchoring uses retained occurrences and preserved
  relative order; it returns evidence of continuity, not a mutation or
  guarantee of unchanged meaning. Annotation lifecycle belongs to the host.
- MAT-045–048: source correspondence is extractive; new text requires new
  material attribution. General derivation relationships are host-owned.
- MAT-049–055: immutable core values, resolver-based reads, no dependency
  on ontology, queries, persistence or Substrate. Operations with explicit
  identities/allocators are deterministic. Missing and empty are distinct.
- MAT-056–066: durable exchange and resource efficiency remain work items.
  Runs avoid storing redundant rendered strings; flat run lists and complete
  history are the simplest baseline, not a complexity or scalability promise.

## Layers

    host / application
        -> model + sequence + edit (pure values and operations)
        -> resolver + material change contract
        -> memory or SQLite reference store (optional)

The reference store checks known leaf bounds and every claimed trace interval
against previously committed occurrences. This verifies exact leaf
correspondence, not the historical truth of a caller's asserted derivation
or the completeness of a trace. Sequence-local paths distinguish repeated
uses but are not persistent IDs; concatenation grouping may change them.
Persisting a sequence allocates fresh placement IDs and retains its supplied
persistent trace steps. Pure edits preserve whole placements and clip the
existing lineage of partial placements; they do not yet record a complete
edit-operation graph or explicit split lineage.

The library does not control actor authentication, access policy, semantic
approval or journal authority. A host must perform its own consistency and
transaction coordination. Resolver reads must return immutable exact values.

## Next experiments

1. Verify the extracted semantics against existing Substrate text fixtures
   and adapt its existing serialization without migrating the journal.
2. Normalized SQLite adapter: see [the persistence experiment](sqlite.md).
   Shared validation, historical reads, reopen and host transaction tests;
   integration and workload measurements remain future work.
3. Portable material closure: see [bundles](bundles.md). Read-only exact
   transfer and merge with conflict detection; writable history restore remains open.
4. Exercise an actual manuscript or agent-context workload; measure
   representation size, local edit and range access costs.

Deferred: persistent recursive composition, floating references, rich text,
CRDTs, semantic/fuzzy reanchoring, search indexing and multi-document
transactions in the reference store. No independent service is required.

## Verification

The initial tests include an independent per-character leaf provenance
oracle over generated operations, historical selection, occurrence reuse,
Unicode, repeated occurrences, exact reanchor, forged leaf lineage,
stale-head rejection and atomic rejection. They do not establish complete
intermediate-lineage proof, corruption resistance, security or
representative performance. Both reference backends run common fixtures,
including counterfeit controls for provenance and revision corruption.
