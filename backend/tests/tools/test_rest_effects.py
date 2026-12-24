"""What a REST call says of whether it did something, and idempotency keys."""

import asyncio

import httpx
import pytest
from pydantic import ValidationError

from app.tools import Effect, ToolCallStatus, ToolError

from .conftest import call, context, make_executor
from .test_rest import config, connector, private_resolver, tool

ARGS = {"contact_id": "c1", "text": "hi"}


def effect(handler, **kwargs) -> Effect:
    note = tool(connector(handler, **kwargs), "crm.add_note")
    with pytest.raises(ToolError) as info:
        asyncio.run(note.perform(ARGS, idempotency_key="k1"))
    return info.value.effect


def with_key(**key):
    operations = [o.model_dump(mode="json", exclude_none=True) for o in config().operations]
    operations[1]["idempotency"] = {"valid_for_seconds": 3600} | key
    return config(operations=operations)


@pytest.mark.parametrize("status", [400, 401, 403, 404, 409, 422, 429, 451])
def test_a_client_error_did_nothing(status):
    assert effect(lambda r: httpx.Response(status)) is Effect.NONE


@pytest.mark.parametrize("status", [301, 302, 303, 307, 408, 500, 502, 503, 504])
def test_a_redirect_or_a_server_error_does_not_say(status):
    assert effect(lambda r: httpx.Response(status)) is Effect.UNKNOWN


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (httpx.ConnectError("refused"), Effect.NONE),
        (httpx.ConnectTimeout("no route"), Effect.NONE),
        (httpx.PoolTimeout("busy"), Effect.NONE),
        (httpx.ReadTimeout("no answer"), Effect.UNKNOWN),
        (httpx.WriteTimeout("half sent"), Effect.UNKNOWN),
        (httpx.ReadError("reset"), Effect.UNKNOWN),
        (httpx.RemoteProtocolError("closed"), Effect.UNKNOWN),
    ],
)
def test_only_an_error_before_anything_was_sent_did_nothing(error, expected):
    def handler(request):
        raise error

    assert effect(handler) is expected


def test_a_refused_host_did_nothing_and_an_answer_too_large_did_something():
    assert effect(lambda r: httpx.Response(200), resolver=private_resolver) is Effect.NONE
    small = config(max_response_bytes=10)
    assert effect(lambda r: httpx.Response(201, text="x" * 99), cfg=small) is Effect.DONE
    assert effect(lambda r: httpx.Response(500, text="x" * 99), cfg=small) is Effect.UNKNOWN


@pytest.mark.parametrize(
    ("key", "header", "value"),
    [
        ({}, "Idempotency-Key", "k1"),
        ({"quoted": True}, "Idempotency-Key", '"k1"'),
        ({"header": "X-Request-Id"}, "X-Request-Id", "k1"),
    ],
)
def test_the_key_is_sent_when_the_operation_says_the_service_takes_it(key, header, value):
    seen = []

    def handler(request):
        seen.append(request.headers)
        return httpx.Response(201, json={})

    conn = connector(handler, with_key(**key))
    asyncio.run(tool(conn, "crm.add_note").perform(ARGS, idempotency_key="k1"))
    assert seen[0][header] == value and seen[0]["authorization"].startswith("Bearer ")
    # Without it, nothing is sent: a service that ignores it would not deduplicate.
    asyncio.run(tool(connector(handler), "crm.add_note").perform(ARGS, idempotency_key="k1"))
    assert "Idempotency-Key" not in seen[1]


def test_a_conflict_with_a_key_means_the_first_request_is_still_in_progress():
    assert effect(lambda r: httpx.Response(409), cfg=with_key()) is Effect.UNKNOWN


def test_an_action_with_a_key_is_sent_until_it_is_answered():
    """Through the executor: a service that times out once, then reports what it did."""
    done, seen = {}, []

    def handler(request):
        key = request.headers["Idempotency-Key"]
        seen.append(key)
        first = key not in done
        done.setdefault(key, f"note-{len(done) + 1}")
        if first:
            raise httpx.ReadTimeout("lost answer")
        return httpx.Response(201, json={"id": done[key]})

    note = tool(connector(handler, with_key()), "crm.add_note")
    executor = make_executor([note], {"analyst": ["crm.*"]}, overrides={"crm.add_note": False})
    executor.limits.retry_backoff_seconds = 0
    record = asyncio.run(executor.call(call("crm__add_note", **ARGS), context(sequence=0)))
    assert record.status is ToolCallStatus.EXECUTED and "note-1" in record.result
    assert seen == [record.operation_id] * 2 and len(done) == 1


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"valid_for_seconds": 0}, "greater than 0"),
        ({"header": "Authorization"}, "cannot carry an idempotency key"),
        ({"header": "bad header"}, "cannot carry an idempotency key"),
        ({"header": "Content-Type"}, "already used"),
        ({"forever": True}, "Extra inputs"),
    ],
)
def test_invalid_idempotency_settings_are_refused(change, message):
    with pytest.raises(ValidationError, match=message):
        with_key(**change)


def test_a_read_has_no_idempotency_key():
    operations = [o.model_dump(mode="json", exclude_none=True) for o in config().operations]
    operations[0]["idempotency"] = {"valid_for_seconds": 60}
    with pytest.raises(ValidationError, match="only for operations that write"):
        config(operations=operations)


def test_the_fingerprint_follows_where_a_call_goes_and_holds_no_secret():
    def revision(**overrides):
        return tool(connector(lambda r: None, config(**overrides)), "crm.add_note").revision()

    same = revision()
    assert same == revision(description="Another text", timeout_seconds=3)
    assert same != revision(base_url="https://crm.example.org/api/v1")
    assert same != revision(headers={"X-Team": "sales"})
    assert same != revision(auth={"type": "bearer", "secret_env": "OTHER_TOKEN"})
    target = tool(connector(lambda r: None), "crm.add_note").target()
    assert "crm-secret-token-123" not in str(target)
