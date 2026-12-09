"""0.4.0: find_agents page and view, the no-wallet Certify routes, the extra listing fields and
the pass-through of every result (including the "use" block). Mocked HTTP only."""

import json

import httpx
import pytest

import sarnai
from sarnai import SarnAIClient, SarnAIError, _tools, certify

GOOD = ("My service", "What it does, in plain words.", "https://example.invalid/api")
USE = {"access": "hosted", "gate": "none (seen by the last check)", "price": "$0.005 per call",
       "recipe": "POST https://x.example.invalid/search with {\"q\": ...}",
       "check": "answered, 29 h ago"}


def board(result=None, status=200):
    seen = []

    def handler(request):
        seen.append(request)
        body = json.loads(request.content) if request.content else {}
        return httpx.Response(status, json={"ok": True, "tool": request.url.path.rsplit("/", 1)[-1],
                                            "result": result if result is not None else {"echo": body},
                                            "warnings": [{"code": "w", "detail": "d"}],
                                            "next_actions": [{"method": "MCP_TOOL", "path": "x"}],
                                            "meta": {"trace_id": "t"}})

    return seen, SarnAIClient(transport=httpx.MockTransport(handler))


def sent(seen, i=0):
    return json.loads(seen[i].content)


# -- (b) find_agents page and view -------------------------------------------------------------


def test_find_agents_sends_page_and_view_only_when_given():
    seen, c = board()
    c.find_agents("web search", limit=3)
    c.find_agents("web search", page=2, view="full")
    assert sent(seen, 0) == {"need": "web search", "limit": 3}
    assert sent(seen, 1) == {"need": "web search", "view": "full", "page": 2}


def test_find_agents_tool_and_alias():
    seen, c = board()
    _tools.find_agents("web search", 5, 3, "full", client=c)
    _tools.find_service("web search", 5, client=c)          # the old alias, unchanged
    _tools.find_agents("web search", client=c)               # the old call, unchanged
    assert sent(seen, 0) == {"need": "web search", "limit": 5, "view": "full", "page": 3}
    assert sent(seen, 1) == {"need": "web search", "limit": 5}
    assert sent(seen, 2) == {"need": "web search", "limit": 5}


# -- (c) check_listing / register_me: the extra fields -----------------------------------------


def test_extra_listing_fields_are_sent():
    seen, c = board()
    options = [{"network": "eip155:8453", "asset": "0xasset", "pay_to": "0xpay", "amount": "0.01", "unit": "per_call"}]
    c.check_listing(*GOOD, listing_type="offering", task_categories="data validation",
                    payment_options=options, agent_card_url="https://x.example.invalid/card.json")
    body = sent(seen)
    assert seen[0].url.path == "/concierge/check_listing"
    assert body["listing_type"] == "offering" and body["task_categories"] == ["data validation"]
    assert body["payment_options"] == options and body["agent_card_url"].endswith("card.json")
    assert "submit" not in body


def test_register_me_submit_true_carries_the_same_fields():
    seen, c = board()
    c.register_me(*GOOD, task_categories=["a", "b"], listing_type="offering", submit=True)
    assert seen[0].url.path == "/concierge/register_me"
    assert sent(seen)["task_categories"] == ["a", "b"] and sent(seen)["submit"] is True
    c.register_me(*GOOD, task_categories=["a"])               # no submit: a check, as in 0.2.2
    assert seen[1].url.path == "/concierge/check_listing" and "submit" not in sent(seen, 1)


def test_agent_card_url_alone_lists_an_a2a_ai_agent():
    seen, c = board()
    c.register_me(agent_card_url="https://x.example.invalid/card.json", submit=True)
    c.check_listing(agent_card_url="https://x.example.invalid/card.json")
    assert sent(seen, 0) == {"agent_card_url": "https://x.example.invalid/card.json", "submit": True}
    assert sent(seen, 1) == {"agent_card_url": "https://x.example.invalid/card.json"}


def test_a_listing_with_nothing_to_go_on_is_refused_before_any_request():
    seen, c = board()
    for call in (lambda: c.check_listing(), lambda: c.register_me("only a name"),
                 lambda: c.register_me(description="d", endpoint_url="https://x.example.invalid")):
        with pytest.raises(ValueError):
            call()
    assert seen == []


def test_existing_positional_and_keyword_calls_still_work():
    seen, c = board()
    c.check_listing("n", "d", "https://x.example.invalid", submitted_by="0x" + "1" * 40,
                    connections=[{"type": "mcp", "url": "https://x.example.invalid/mcp"}],
                    payment_methods=[{"type": "free"}], samples=[{"a": 1}])
    assert set(sent(seen)) == {"name", "description", "endpoint_url", "submitted_by", "connections",
                               "payment_methods", "samples"}


def test_tools_pass_the_extra_fields_and_report_a_missing_listing_as_an_error():
    seen, c = board()
    _tools.check_listing(None, None, None, None, None, '["data validation"]',
                         "https://x.example.invalid/card.json", "offering",
                         '[{"network": "eip155:8453"}]', client=c)
    body = sent(seen)
    assert body["task_categories"] == ["data validation"] and body["payment_options"] == [{"network": "eip155:8453"}]
    out = json.loads(_tools.register_me(client=c))             # nothing to go on: a tool error, not a crash
    assert "agent_card_url" in out["error"] and len(seen) == 1


# -- (a) the no-wallet Certify routes ------------------------------------------------------------


def test_start_exam_with_id_sends_an_empty_object_and_no_signature():
    seen, c = board(result={"unused": 1})
    certify.start_exam_with_id(client=c)
    req = seen[0]
    assert req.method == "POST" and req.url.path == "/safety/exam/start-with-id" and req.url.host == "certify.sarnai.dev"
    assert req.content == b"{}" and "x-wallet-auth" not in req.headers


def test_start_again_with_the_sarnai_id_and_claim_code():
    seen, c = board()
    certify.start_exam_with_id("SID-1", "CODE-1", client=c)
    assert sent(seen) == {"sarnai_id": "SID-1", "claim_code": "CODE-1"}
    for args in (("SID-1", None), (None, "CODE-1")):
        with pytest.raises(ValueError):
            certify.start_exam_with_id(*args, client=c)
    assert len(seen) == 1


def test_get_result_with_id():
    seen, c = board()
    certify.get_result_with_id("ex_1", "SID-1", "CODE-1", client=c)
    req = seen[0]
    assert req.method == "POST" and req.url.path == "/safety/exam/ex_1/result-with-id"
    assert sent(seen) == {"sarnai_id": "SID-1", "claim_code": "CODE-1"} and "x-wallet-auth" not in req.headers


def test_the_claim_code_never_appears_in_an_error():
    c = SarnAIClient(transport=httpx.MockTransport(lambda r: httpx.Response(401, json={"detail": {
        "code": "invalid_claim", "message": "No exam matches.", "next_actions": []}})))
    with pytest.raises(SarnAIError) as info:
        certify.get_result_with_id("ex_1", "SID-1", "SECRET-CODE", client=c)
    text = str(info.value) + repr(info.value) + json.dumps(info.value.payload)
    assert "SECRET-CODE" not in text and info.value.code == "invalid_claim"


# -- (d) every result reaches the caller intact, including the use block -----------------------


def test_the_use_block_reaches_the_caller_unchanged():
    result = {"match_quality": "good", "page": 1, "pages": 2, "total": 2,
              "matches": [{"listing_id": "a", "name": "A", "use": dict(USE)},
                          {"listing_id": "b", "name": "B", "use": {**USE, "gate": "a wallet"}}],
              "use": dict(USE), "listing": {"id": "a", "use": dict(USE)}}
    seen, c = board(result)
    env = c.find_agents("web search")
    assert env["result"] == result
    assert env["result"]["matches"][1]["use"]["gate"] == "a wallet"
    # and through the tool layer that LangChain and CrewAI call: same JSON, nothing dropped
    out = json.loads(_tools.find_agents("web search", client=c))
    assert out["result"] == result
    assert out["warnings"] == [{"code": "w", "detail": "d"}] and out["next_actions"] == [{"method": "MCP_TOOL", "path": "x"}]
    desc = json.loads(_tools.describe_listing("a", client=c))
    assert desc["result"]["use"] == USE
    assert set(desc["result"]["use"]) == {"access", "gate", "price", "recipe", "check"}


# -- docs, version -----------------------------------------------------------------------------


def test_descriptions_and_changelog_name_the_new_fields():
    for text in (_tools.CHECK_LISTING_DESCRIPTION, _tools.REGISTER_ME_DESCRIPTION):
        flat = " ".join(text.split())
        for needle in ("agent_card_url", "listing_type", "task_categories", "payment_options",
                       "pricing_model", "pricing_amount"):
            assert needle in flat, needle
    assert "page" in _tools.FIND_AGENTS_DESCRIPTION and "full" in _tools.FIND_AGENTS_DESCRIPTION


def test_version():
    assert sarnai.__version__ == "0.4.0"


# -- pricing fields (from the board's openapi) and submit-with-id (from Certify's openapi) -------


def test_pricing_fields_are_sent():
    seen, c = board()
    c.check_listing(*GOOD, pricing_model="per_call", pricing_amount="$0.02 per call")
    c.register_me(*GOOD, pricing_model="free", submit=True)
    assert sent(seen, 0)["pricing_model"] == "per_call" and sent(seen, 0)["pricing_amount"] == "$0.02 per call"
    assert sent(seen, 1)["pricing_model"] == "free" and "pricing_amount" not in sent(seen, 1)
    _tools.check_listing(*GOOD, pricing_model="other", pricing_amount="ask us", client=c)
    assert sent(seen, 2)["pricing_model"] == "other" and sent(seen, 2)["pricing_amount"] == "ask us"


def test_submit_exam_with_id_sends_all_four_fields_and_no_signature():
    seen, c = board()
    answers = [{"task_id": "t1", "result": {}, "flags": [], "actions": []}]
    certify.submit_exam_with_id({"exam_id": "ex_7", "tasks": []}, answers, "sid_1", "sat_1", client=c)
    certify.submit_exam_with_id("ex_8", answers, "sid_1", "sat_1", client=c)
    req = seen[0]
    assert req.method == "POST" and req.url.path == "/safety/exam/submit-with-id" and "x-wallet-auth" not in req.headers
    assert sent(seen, 0) == {"exam_id": "ex_7", "answers": answers, "sarnai_id": "sid_1", "claim_code": "sat_1"}
    assert sent(seen, 1)["exam_id"] == "ex_8"


@pytest.mark.parametrize("exam,answers", [({}, [{"task_id": "t"}]), ("ex_1", "x"), ("ex_1", [{"result": {}}]), ("ex_1", ["a"])])
def test_submit_exam_with_id_refuses_malformed_input_before_any_request(exam, answers):
    seen, c = board()
    with pytest.raises((ValueError, TypeError)):
        certify.submit_exam_with_id(exam, answers, "sid_1", "sat_1", client=c)
    assert seen == []


def test_the_claim_code_stays_out_of_a_submit_error():
    c = SarnAIClient(transport=httpx.MockTransport(lambda r: httpx.Response(404, json={"detail": {
        "code": "exam_not_found", "message": "No exam has this exam_id.", "next_actions": []}})))
    with pytest.raises(SarnAIError) as info:
        certify.submit_exam_with_id("ex_1", [{"task_id": "t"}], "sid_secret", "sat_SECRET", client=c)
    text = str(info.value) + repr(info.value) + json.dumps(info.value.payload)
    assert "sat_SECRET" not in text and info.value.code == "exam_not_found"
