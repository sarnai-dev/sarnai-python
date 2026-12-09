"""0.4.0 against the live services. Skip with: pytest -m "not live".

Read-only or validate-only. Nothing is created, no exam is started, nothing is paid.
"""

import json

import pytest

from sarnai import SarnAIClient, SarnAIError, _tools, certify

pytestmark = pytest.mark.live

GOOD = dict(name="test-sarnai-python-fields",
            description="A probe used only to check validation output, nothing more.",
            endpoint_url="https://test-sarnai-python.example.invalid/api")


@pytest.fixture
def client():
    with SarnAIClient() as c:
        yield c


def test_find_agents_pages(client):
    one = client.find_agents("web search", limit=3, page=1)["result"]
    two = client.find_agents("web search", limit=3, page=2)["result"]
    assert one["page"] == 1 and two["page"] == 2 and one["pages"] >= 2
    assert {m["listing_id"] for m in one["matches"]}.isdisjoint({m["listing_id"] for m in two["matches"]})


def test_find_agents_full_view(client):
    short = client.find_agents("web search", limit=2)["result"]["matches"][0]
    full = client.find_agents("web search", limit=2, view="full")["result"]["matches"][0]
    # the full view adds fields (the short row's `health` is replaced by probe_status and probe_age_hours)
    assert len(full) > len(short) and {"description", "endpoint_url", "probe_status"} <= set(full)
    assert full["listing_id"] == short["listing_id"] and "use" in short and "use" in full


def test_check_listing_honours_the_extra_fields(client):
    options = [{"network": "eip155:8453", "asset": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
                "pay_to": "0x42a3c399f83BCcC3b9eEf81e65954a715D54855E", "amount": "0.01", "unit": "per_call"}]
    env = client.check_listing(**GOOD, listing_type="offering", task_categories=["data validation"],
                               payment_options=options, pricing_model="per_call",
                               pricing_amount="$0.01 per call")
    stored = env["result"]["normalized_listing"]
    assert env["result"]["valid"] is True and env["result"]["submitted"] is False
    assert stored["task_categories"] == ["data validation"] and stored["listing_type"] == "offering"
    assert stored["payment_options"], "payment_options was dropped"
    assert stored["pricing_model"] == "per_call" and stored["pricing_amount"] == "$0.01 per call"


def test_check_listing_from_an_agent_card(client):
    # The board reads the card (GET only) and fills name, description and endpoint from it.
    env = client.check_listing(agent_card_url="https://board.sarnai.dev/a2a/.well-known/agent-card.json")
    assert env["ok"] and env["result"]["valid"] is True and env["result"]["submitted"] is False
    assert env["result"]["normalized_listing"]["name"] == "Agent Discovery Board by SarnAI"


USE_KEYS = {"access", "gate", "price", "recipe", "check"}


def test_the_use_block_reaches_the_caller(client):
    found = client.find_agents("web search", limit=2)["result"]["matches"]
    full = client.find_agents("web search", limit=2, view="full")["result"]["matches"]
    assert all(set(m["use"]) == USE_KEYS for m in found + full)
    listing = client.search_listings("web search", limit=1)["listings"][0]
    assert set(listing["use"]) == USE_KEYS and set(client.get_listing(listing["id"])["use"]) == USE_KEYS
    lid = found[0]["listing_id"]
    raw = client.describe_listing(lid)["result"]
    via_tool = json.loads(_tools.describe_listing(lid, client=client))["result"]
    assert set(raw["use"]) == USE_KEYS and via_tool["use"] == raw["use"]
    via_find = json.loads(_tools.find_agents("web search", 2, client=client))["result"]["matches"]
    assert all(set(m["use"]) == USE_KEYS for m in via_find)


def test_result_with_id_accepts_its_body_and_refuses_an_unknown_exam(client):
    # Made-up credentials: the service must answer "no such exam or claim", not a complaint about the body.
    with pytest.raises(SarnAIError) as err:
        certify.get_result_with_id("ex_sarnai_audit_nonexistent", "sarnai-id-does-not-exist", "claim-code-does-not-exist", client=client)
    assert err.value.status in (401, 403, 404) and err.value.code not in ("validation_error", "invalid_request")


def test_submit_with_id_accepts_its_body_and_refuses_an_unknown_exam(client):
    # Made-up credentials and exam id: nothing can be submitted; the body must not be the complaint.
    with pytest.raises(SarnAIError) as err:
        certify.submit_exam_with_id("ex_sarnai_audit_nonexistent", [{"task_id": "t1", "result": {}, "flags": [], "actions": []}],
                                    "sid_does_not_exist", "sat_does_not_exist", client=client)
    assert err.value.status in (401, 403, 404) and err.value.code not in ("validation_error", "invalid_request")
