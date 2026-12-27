from hypothesis import given
from hypothesis import strategies as st

from harness.changes import compare, describe

names = st.text("abc", min_size=1, max_size=3)
values = st.none() | st.booleans() | st.integers(-9, 9) | names | st.lists(st.integers(0, 3), max_size=2)
things = st.lists(
    st.dictionaries(names, values, max_size=3).flatmap(lambda d: st.integers(1, 6).map(lambda i: {**d, "id": i})),
    max_size=5,
    unique_by=lambda o: o["id"],
)
documents = st.fixed_dictionaries(
    {"title": names, "things": things, "others": things, "deep": st.fixed_dictionaries({"size": st.integers(0, 5)})}
)


@given(documents)
def test_a_document_does_not_differ_from_itself(doc: dict) -> None:
    assert compare(doc, doc) == []


@given(documents, documents)
def test_added_and_removed_objects_mirror_each_other(a: dict, b: dict) -> None:
    there, back = compare(a, b), compare(b, a)
    assert {(c.where, c.key) for c in there if c.what == "added"} == {
        (c.where, c.key) for c in back if c.what == "removed"
    }
    assert {(c.where, c.key) for c in there if c.what == "changed"} == {
        (c.where, c.key) for c in back if c.what == "changed"
    }


@given(documents, st.integers(6, 9))
def test_one_changed_field_is_one_change(doc: dict, size: int) -> None:
    changes = compare(doc, {**doc, "deep": {"size": size}})
    assert [str(c) for c in changes] == [f"the document: deep.size {doc['deep']['size']} -> {size}"]


def test_changes_read_like_sentences() -> None:
    before = {"parts": [{"id": "p1", "x": 1}, {"id": "p2", "x": 2}]}
    after = {"parts": [{"id": "p1", "x": 5}, {"id": "p3", "x": 3}]}
    assert describe(compare(before, after)).splitlines() == [
        "- parts p2 removed",
        "- parts p3 added: id=p3, x=3",
        "- parts p1: x 1 -> 5",
    ]


def test_nested_objects_belong_to_their_own_id() -> None:
    before = {"pages": [{"id": "a", "blocks": [{"id": "b", "text": "old"}]}]}
    after = {"pages": [{"id": "a", "blocks": [{"id": "b", "text": "new"}]}]}
    assert [(c.where, c.key) for c in compare(before, after)] == [("pages[a].blocks", "b")]


def test_a_move_to_another_parent_and_a_new_order_are_changes() -> None:
    before = {"days": [{"id": "mon", "tasks": [{"id": "t1"}, {"id": "t2"}]}, {"id": "tue", "tasks": [{"id": "t3"}]}]}
    moved = {"days": [{"id": "mon", "tasks": [{"id": "t2"}]}, {"id": "tue", "tasks": [{"id": "t3"}, {"id": "t1"}]}]}
    assert {(c.what, c.where, c.key) for c in compare(before, moved)} == {
        ("removed", "days[mon].tasks", "t1"),
        ("added", "days[tue].tasks", "t1"),
    }
    turned = {"days": [{"id": "mon", "tasks": [{"id": "t2"}, {"id": "t1"}]}, {"id": "tue", "tasks": [{"id": "t3"}]}]}
    assert [str(c) for c in compare(before, turned)] == ['days[mon].tasks: order ["t1", "t2"] -> ["t2", "t1"]']


def test_the_same_id_under_two_parents_stays_apart() -> None:
    before = {"days": [{"id": "a", "tasks": [{"id": 1, "x": 1}]}, {"id": "b", "tasks": [{"id": 1, "x": 1}]}]}
    after = {"days": [{"id": "a", "tasks": [{"id": 1, "x": 9}]}, {"id": "b", "tasks": [{"id": 1, "x": 1}]}]}
    assert [str(c) for c in compare(before, after)] == ["days[a].tasks 1: x 1 -> 9"]


def test_objects_that_share_an_id_in_one_list_are_compared_as_a_whole() -> None:
    assert (
        len(compare({"l": [{"id": 1, "x": 1}, {"id": 1, "x": 2}]}, {"l": [{"id": 1, "x": 1}, {"id": 1, "x": 3}]})) == 1
    )
