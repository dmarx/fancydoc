import json
import unittest
from uuid import uuid4

from fancydoc import (
    CompositionAddress, Conflict, Fragment, FragmentAddress, Interval, MaterialChange,
    MaterialError, MemoryStore, Selection, UnavailableMaterial, concat, from_fragment,
    materialize, replace_range, resolve, select,
)
from fancydoc.bundle import MaterialBundle, dumps, export_bundle, loads
from fancydoc.sqlite import SQLiteStore


class BundleTests(unittest.TestCase):
    def fixture(self, store):
        a = Fragment.introduce("A😀e\u0301", "Alice", source="source:1")
        b = Fragment.introduce("same", "Bob")
        c = Fragment.introduce("same", "Carol")
        base = store.apply(materialize(concat(from_fragment(a), from_fragment(b)),
                                       uuid4(), new_fragments=(a,b)))
        next_address = store.apply(replace_range(store.composition(base), 4, 4,
                                                 from_fragment(c), new_fragments=(c,)))
        seq = resolve(next_address, store)[1:7]
        derived = store.apply(materialize(concat(seq, seq), uuid4()))
        unused = store.apply(materialize(from_fragment(Fragment.introduce("", "A")),
                                         uuid4()))
        root = Selection(derived, (Interval(0,3), Interval(6,9)))
        return a,b,c,base,next_address,derived,unused,root

    def test_roundtrip_both_backends_and_exact_closure(self):
        for factory in (MemoryStore, SQLiteStore):
            with self.subTest(backend=factory.__name__):
                store = factory()
                if hasattr(store,"close"):
                    self.addCleanup(store.close)
                a,b,c,base,current,derived,unused,root = self.fixture(store)
                bundle = export_bundle(store, (root, FragmentAddress(b.id)))
                self.assertTrue(bundle.complete)
                self.assertEqual({x.address for x in bundle.compositions}, {current,derived})
                self.assertNotIn(base, {x.address for x in bundle.compositions})
                self.assertNotIn(unused, {x.address for x in bundle.compositions})
                self.assertEqual({f.id for f in bundle.fragments}, {a.id,b.id,c.id})
                raw = dumps(bundle)
                read = loads(raw)
                self.assertEqual(dumps(read), raw)
                self.assertEqual(read.roots, bundle.roots)
                self.assertEqual(read.fragment(a.id), a)
                self.assertNotEqual(read.fragment(b.id), read.fragment(c.id))
                self.assertEqual(resolve(derived, read), resolve(derived, store))
                self.assertEqual(select(root, read), select(root, store))
                self.assertEqual(select(root, read).render(read), "😀e\u0301"*2)
                with self.assertRaises(UnavailableMaterial):
                    read.composition(base)
                self.assertFalse(hasattr(read, "apply"))

    def test_partial_and_merge(self):
        store = MemoryStore()
        a,b,c,base,current,derived,unused,root = self.fixture(store)
        full = export_bundle(store,(root,))
        partial = MaterialBundle((root,), tuple(f for f in full.fragments if f.id != a.id),
                                 tuple(r for r in full.compositions if r.address != current))
        self.assertEqual(set(partial.external), {FragmentAddress(a.id),current})
        self.assertFalse(partial.complete)
        with self.assertRaises(UnavailableMaterial):
            loads(dumps(partial))
        decoded = loads(dumps(partial), allow_partial=True)
        with self.assertRaises(UnavailableMaterial):
            select(root, decoded).render(decoded)
        with self.assertRaises(UnavailableMaterial):
            export_bundle(decoded,(root,))
        self.assertEqual(export_bundle(decoded,(root,),allow_partial=True).external,
                         decoded.external)
        fixed = decoded.merge(export_bundle(store,(current,)))
        self.assertTrue(fixed.complete)
        self.assertEqual(resolve(derived,fixed),resolve(derived,store))

    def test_missing_lineage_does_not_claim_complete(self):
        store = MemoryStore()
        *_, current,derived,unused,root = self.fixture(store)
        full = export_bundle(store,(root,))
        partial = MaterialBundle((root,), full.fragments,
                                 tuple(r for r in full.compositions if r.address != current))
        self.assertFalse(partial.complete)
        self.assertEqual(partial.external,(current,))
        # Renderable leaf text does not imply that lineage closure is complete.
        self.assertEqual(select(root,partial).render(partial),select(root,store).render(store))

    def test_false_external_and_forged_trace(self):
        store = MemoryStore()
        a,b,c,base,current,derived,unused,root = self.fixture(store)
        raw = json.loads(dumps(export_bundle(store,(root,))))
        raw["fragments"] = [f for f in raw["fragments"] if f["id"] != str(a.id)]
        with self.assertRaises(MaterialError):
            loads(json.dumps(raw),allow_partial=True)
        raw = json.loads(dumps(export_bundle(store,(root,))))
        revision = next(r for r in raw["compositions"] if r["address"][1] == str(derived.composition))
        revision["placements"][0]["lineage"][0][2][0] = 0
        revision["placements"][0]["lineage"][0][2][1] = 3
        with self.assertRaises(MaterialError):
            loads(json.dumps(raw))

    def test_conflict_and_history(self):
        store = MemoryStore()
        a,b,c,base,current,derived,unused,root = self.fixture(store)
        full = export_bundle(store,(base,current))
        incompatible = MaterialBundle((FragmentAddress(a.id),),
                                      (Fragment(a.id,"different",("Alice",)),),())
        with self.assertRaises(Conflict):
            full.merge(incompatible)
        raw = json.loads(dumps(full))
        latest = next(r for r in raw["compositions"] if r["address"][2] == 2)
        latest["placements"][0]["fragment"] = str(b.id)
        with self.assertRaises(Conflict):
            loads(json.dumps(raw))
        # Exact revision conflicts are also rejected across separate bundles.
        raw = json.loads(dumps(export_bundle(store,(base,))))
        raw["compositions"][0]["placements"].reverse()
        with self.assertRaises(Conflict):
            full.merge(loads(json.dumps(raw)))

    def test_wire_rejections_empty_and_missing_roots(self):
        empty = Fragment.introduce("", "A")
        full = MaterialBundle((FragmentAddress(empty.id),), (empty,), ())
        self.assertTrue(loads(dumps(full)).complete)
        self.assertEqual(resolve(full.roots[0],full).render(full),"")
        raw = json.loads(dumps(full))
        raw["format"] = "future"
        with self.assertRaises(MaterialError):
            loads(json.dumps(raw))
        with self.assertRaises(MaterialError):
            loads(b'{"format":"one","format":"two"}')
        missing = MaterialBundle((CompositionAddress(uuid4(),8),),(),())
        self.assertFalse(missing.complete)
        self.assertEqual(loads(dumps(missing),allow_partial=True).external,missing.roots)
        with self.assertRaises(MaterialError):
            MaterialBundle((Selection(FragmentAddress(empty.id),(Interval(0,1),)),),(empty,),())

    def test_cyclic_declared_trace_rejected(self):
        store = MemoryStore()
        a,b,c,base,current,derived,unused,root = self.fixture(store)
        raw = json.loads(dumps(export_bundle(store,(root,))))
        revision = next(r for r in raw["compositions"] if r["address"][1] == str(derived.composition))
        p = revision["placements"][0]
        size = p["range"][1] - p["range"][0]
        p["lineage"] = [[revision["address"],p["id"],[0,size]]]
        with self.assertRaisesRegex(MaterialError,"cyclic"):
            loads(json.dumps(raw))


if __name__ == "__main__":
    unittest.main()
