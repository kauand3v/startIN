"""Conversations that had a run with images: the mark, who it reaches and how it ends."""

import sqlite3

import pytest

from app.core.db import SQLiteDatabase
from app.memory import ConversationStore, SQLiteRunStore
from app.orchestration import Run, RunAttachment

A1 = RunAttachment(label="A1", id="a" * 32, media_type="image/png", width=640, height=480)


def turn(store, tenant, conversation, run_id):
    store.record_turn(
        tenant, conversation.id, run_id=run_id, objective="q", output="a", citations=[]
    )


def contexts(store, tenant, conversation):
    return [(m.run_id, m.image_context) for m in store.messages(tenant, conversation.id)]


def test_a_conversation_is_marked_once_a_run_with_images_joins_it(db):
    store = ConversationStore(db)
    conversation, other = store.create("acme"), store.create("acme")
    assert store.has_image_history("acme", conversation.id) is False
    assert conversation.has_image_history is False

    assert store.mark_images("acme", conversation.id, run_id="r1") is True
    assert store.mark_images("acme", conversation.id, run_id="r1") is True  # again: no change

    assert store.has_image_history("acme", conversation.id) is True
    # Seen from the run that brought the images, no other run had any.
    assert store.has_image_history("acme", conversation.id, exclude_run="r1") is False
    assert store.has_image_history("acme", conversation.id, exclude_run="r2") is True
    # Other conversations of the tenant are independent.
    assert store.has_image_history("acme", other.id) is False
    assert store.get("acme", conversation.id).has_image_history is True
    assert {c.id: c.has_image_history for c in store.list("acme")} == {
        conversation.id: True,
        other.id: False,
    }


def test_the_mark_does_not_cross_tenants(db):
    store = ConversationStore(db)
    mine = store.create("acme")
    assert store.mark_images("globex", mine.id, run_id="r1") is False
    assert store.has_image_history("acme", mine.id) is False

    store.mark_images("acme", mine.id, run_id="r1")
    assert store.has_image_history("globex", mine.id) is False


def test_a_missing_conversation_cannot_be_marked(db):
    store = ConversationStore(db)
    assert store.mark_images("acme", "f" * 32, run_id="r1") is False


def test_messages_say_how_they_relate_to_images(db):
    store = ConversationStore(db)
    conversation = store.create("acme")
    turn(store, "acme", conversation, "before")
    store.mark_images("acme", conversation.id, run_id="images")
    turn(store, "acme", conversation, "images")
    turn(store, "acme", conversation, "after")

    assert contexts(store, "acme", conversation) == [
        ("before", None),
        ("before", None),
        ("images", "attached"),
        ("images", "attached"),
        ("after", "inherited"),
        ("after", "inherited"),
    ]
    assert [m.image_context for m in store.history("acme", conversation.id)] == [
        None,
        None,
        "attached",
        "attached",
        "inherited",
        "inherited",
    ]


def test_a_run_with_images_that_leaves_no_message_leaves_the_mark(db):
    store = ConversationStore(db)
    conversation = store.create("acme")
    store.mark_images("acme", conversation.id, run_id="failed")
    turn(store, "acme", conversation, "next")
    assert contexts(store, "acme", conversation) == [("next", "inherited")] * 2


def test_deleting_the_conversation_removes_its_mark_and_no_other(db):
    store = ConversationStore(db)
    gone, kept = store.create("acme"), store.create("acme")
    for conversation in (gone, kept):
        store.mark_images("acme", conversation.id, run_id=f"r-{conversation.id}")

    assert store.delete("acme", gone.id)

    rows = db.query("SELECT conversation_id FROM conversation_image_runs")
    assert [row["conversation_id"] for row in rows] == [kept.id]
    assert store.has_image_history("acme", kept.id)


def test_the_mark_survives_a_restart(db):
    store = ConversationStore(db)
    conversation = store.create("acme")
    store.mark_images("acme", conversation.id, run_id="r1")
    turn(store, "acme", conversation, "r1")

    reopened = SQLiteDatabase(db.path)
    try:
        again = ConversationStore(reopened)
        assert again.has_image_history("acme", conversation.id)
        assert contexts(again, "acme", conversation) == [("r1", "attached")] * 2
    finally:
        reopened.close()


def test_a_mark_that_cannot_be_written_raises(db):
    store = ConversationStore(db)
    conversation = store.create("acme")
    db.execute("DROP TABLE conversation_image_runs")
    with pytest.raises(sqlite3.OperationalError):
        store.mark_images("acme", conversation.id, run_id="r1")
    with pytest.raises(sqlite3.OperationalError):
        store.has_image_history("acme", conversation.id)


# --- Conversations from before the mark existed ---------------------------------


def test_conversations_from_before_the_mark_are_marked_at_startup(db):
    """A database written by the previous version: runs and messages, no marks."""
    store, runs = ConversationStore(db), SQLiteRunStore(db)
    with_images, text_only = store.create("acme"), store.create("acme")

    def run(run_id, tenant, conversation_id, attachments=()):
        value = Run(
            id=run_id,
            objective="q",
            tenant_id=tenant,
            conversation_id=conversation_id,
            attachments=list(attachments),
        )
        runs.save(value)

    run("before", "acme", with_images.id)
    turn(store, "acme", with_images, "before")
    run("images", "acme", with_images.id, [A1])
    turn(store, "acme", with_images, "images")
    run("after", "acme", with_images.id)
    turn(store, "acme", with_images, "after")
    run("text", "acme", text_only.id)
    turn(store, "acme", text_only, "text")
    # Neither of these belongs to a conversation of its tenant.
    run("alone", "acme", None, [A1])
    run("foreign", "globex", text_only.id, [A1])
    db.execute("DROP TABLE conversation_image_runs")

    for _ in range(2):  # the second start changes nothing
        store = ConversationStore(db)
        assert store.has_image_history("acme", with_images.id)
        assert not store.has_image_history("acme", text_only.id)
        assert [c for _, c in contexts(store, "acme", with_images)] == [
            None,
            None,
            "attached",
            "attached",
            "inherited",
            "inherited",
        ]
        assert {c for _, c in contexts(store, "acme", text_only)} == {None}


def test_a_run_record_that_cannot_be_read_counts_as_one_with_images(db):
    store, runs = ConversationStore(db), SQLiteRunStore(db)
    conversation = store.create("acme")
    runs.save(Run(id="r1", objective="q", tenant_id="acme", conversation_id=conversation.id))
    db.execute("UPDATE runs SET data = '{\"attachments\": [' WHERE id = 'r1'")
    db.execute("DROP TABLE conversation_image_runs")
    assert ConversationStore(db).has_image_history("acme", conversation.id)


def test_startup_needs_no_run_table(db):
    assert ConversationStore(db).list("acme") == []
