import random
from fancydoc.sqlite import SQLiteStore
import unittest
from uuid import uuid4

from fancydoc import (
    AttributedSequence, CompositionAddress, Conflict, Fragment, FragmentAddress, Interval,
    MaterialChange, MaterialError, MaterialRange, MemoryStore, Placement, Selection,
    TraceStep, UnavailableMaterial, concat, from_composition, from_fragment,
    materialize, reanchor, replace, replace_range, resolve, select,
)


def save(store, *fragments):
    return store.apply(materialize(concat(*(from_fragment(f) for f in fragments)),
                                   uuid4(), new_fragments=fragments))


class MaterialTests(unittest.TestCase):
    def make_store(self):
        return MemoryStore()

    def setUp(self):
        self.store = self.make_store()
        if hasattr(self.store, 'close'):
            self.addCleanup(self.store.close)
        self.a = Fragment.introduce("A😀e\u0301", "Alice")
        self.b = Fragment.introduce(" A\r\n", "Bob")
        self.address = save(self.store, self.a, self.b)
        self.base = self.store.composition(self.address)
        self.seq = resolve(self.address, self.store)

    def test_identity_and_unicode(self):
        other = Fragment.introduce(self.a.text, "Other")
        address = save(self.store, self.a, other)
        result = resolve(address, self.store)
        self.assertEqual(result.render(self.store), self.a.text * 2)
        self.assertNotEqual(result.runs[0].material.fragment, result.runs[1].material.fragment)
        self.assertEqual(self.seq[1:4].render(self.store), "😀e\u0301")
        self.assertEqual(self.seq.render(self.store), self.a.text + self.b.text)
        with self.assertRaises(MaterialError):
            Fragment.introduce("\ud800", "A")

    def test_repeat_and_trace(self):
        twice = concat(self.seq, self.seq)
        self.assertEqual(twice.render(self.store), self.seq.render(self.store) * 2)
        self.assertEqual(len({r.occurrence for r in twice.runs}), 4)
        hits = twice.occurrences(MaterialRange(self.a.id, Interval(1, 3)))
        self.assertEqual([h.output for h in hits], [Interval(1, 3), Interval(len(self.seq)+1, len(self.seq)+3)])
        self.assertEqual(hits[0].run.lineage[0].interval, Interval(1, 3))

    def test_persistent_derived_trace(self):
        excerpt = self.seq[2:6]
        derived = self.store.apply(materialize(concat(excerpt, excerpt), uuid4()))
        result = resolve(derived, self.store)
        self.assertEqual(result.render(self.store), excerpt.render(self.store) * 2)
        self.assertEqual(result.runs[0].lineage[1].address, self.address)
        self.assertEqual(result.runs[0].lineage[1].interval, Interval(2, 4))
        self.assertNotEqual(result.runs[0].lineage[0].placement, result.runs[2].lineage[0].placement)

    def test_edit_and_reanchor(self):
        extra = Fragment.introduce("X", "Carol")
        sel = Selection(self.address, (Interval(4, 6),))
        change = replace_range(self.base, 4, 4, from_fragment(extra), new_fragments=(extra,))
        address = self.store.apply(change)
        new = self.store.composition(address)
        self.assertEqual(new.placements[0], self.base.placements[0])
        self.assertEqual(new.placements[-1], self.base.placements[-1])
        self.assertEqual(resolve(address, self.store).render(self.store), self.a.text+"X"+self.b.text)
        self.assertEqual(select(sel, self.store).render(self.store), self.b.text[:2])
        result = reanchor(sel, self.base, new)
        self.assertEqual(result.status, "exact")
        self.assertEqual(result.selection.intervals, (Interval(5, 7),))
        with self.assertRaises(Conflict):
            self.store.apply(change)

    def test_split_is_unmapped_and_other_composition_unchanged(self):
        independent = save(self.store, self.a)
        change = replace_range(self.base, 1, 2, AttributedSequence())
        new = self.store.composition(self.store.apply(change))
        result = reanchor(Selection(self.address, (Interval(0, 1),)), self.base, new)
        self.assertEqual(result.status, "unmapped")
        self.assertEqual(resolve(independent, self.store).render(self.store), self.a.text)
        self.assertEqual(resolve(self.address, self.store).render(self.store), self.a.text+self.b.text)

    def test_discontinuous_selection_and_reorder(self):
        sel = Selection(self.address, (Interval(0, 1), Interval(4, 5)))
        self.assertEqual(select(sel, self.store).render(self.store), "A ")
        new = self.store.composition(self.store.apply(MaterialChange(
            self.address.composition, 1, (), tuple(reversed(self.base.placements)))))
        self.assertEqual(reanchor(sel, self.base, new).status, "unmapped")

    def test_history_and_atomic_rejection(self):
        old = self.base.placements[0]
        self.store.apply(MaterialChange(self.address.composition, 1, (), (self.base.placements[1],)))
        fresh = Fragment.introduce("uncommitted", "A")
        bad = Placement(old.id, MaterialRange(self.b.id, Interval(0, 1)))
        with self.assertRaises(Conflict):
            self.store.apply(MaterialChange(self.address.composition, 2, (fresh,), (bad,)))
        with self.assertRaises(UnavailableMaterial):
            self.store.fragment(fresh.id)
        self.assertEqual(self.store.head(self.address.composition), 2)
        restored = self.store.apply(MaterialChange(self.address.composition, 2, (), (old,)))
        self.assertEqual(resolve(restored, self.store).render(self.store), self.a.text)

    def test_missing_invalid_and_empty(self):
        empty = Fragment.introduce("", "A")
        address = save(self.store, empty)
        self.assertEqual(resolve(address, self.store).render(self.store), "")
        self.assertEqual(resolve(FragmentAddress(empty.id), self.store).runs, ())
        with self.assertRaises(UnavailableMaterial):
            resolve(FragmentAddress(uuid4()), self.store)
        with self.assertRaises(MaterialError):
            self.seq.slice(0, len(self.seq)+1)
        with self.assertRaises(Conflict):
            save(self.store, Fragment(self.a.id, "different", ("Alice",)))

    def test_fabricated_lineage_rejected(self):
        fake = Placement.place(MaterialRange(self.b.id, Interval(0, 1)),
                               lineage=(TraceStep(self.address, self.base.placements[0].id, Interval(0, 1)),))
        with self.assertRaises(MaterialError):
            self.store.apply(MaterialChange(uuid4(), None, (), (fake,)))

    def test_character_oracle(self):
        # Independent per-character model, including leaf identity and source offset.
        rng = random.Random(421)
        def oracle(f):
            return [(ch, f.id, i) for i,ch in enumerate(f.text)]
        def observed(s):
            result = []
            text = s.render(self.store)
            for span in s.source_map():
                r = span.run.material
                result.extend((text[i], r.fragment, r.interval.start + i-span.output.start)
                              for i in range(span.output.start,span.output.end))
            return result
        seq, expected = self.seq, oracle(self.a)+oracle(self.b)
        for _ in range(300):
            a = rng.randrange(len(expected)+1)
            b = rng.randrange(a,len(expected)+1)
            op = rng.randrange(4)
            if op == 0:
                seq, expected = seq[a:b], expected[a:b]
            elif op == 1 and len(expected) < 150:
                seq, expected = concat(seq, seq), expected + expected
            elif op == 2:
                seq = replace(seq, a, b, from_fragment(self.a))
                expected[a:b] = oracle(self.a)
            else:
                seq, expected = concat(seq[b:], seq[:a]), expected[b:] + expected[:a]
            self.assertEqual(observed(seq), expected)
            self.assertEqual(len({r.occurrence for r in seq.runs}), len(seq.runs))
            self.assertEqual(seq.render(self.store), "".join(x[0] for x in expected))


class SQLiteMaterialTests(MaterialTests):
    """Run exactly the same material fixtures against normalized SQLite."""
    def make_store(self):
        return SQLiteStore()


if __name__ == "__main__":
    unittest.main()
