"""certify module, mocked HTTP only. Nothing here touches the real service."""

import base64
import hashlib
import json
import re
from pathlib import Path

import httpx
import pytest

import sarnai
from sarnai import PaymentRequiredError, SarnAIClient, SarnAIError, certify

ROOT = Path(__file__).resolve().parent.parent
EVM = "0x" + "AbCdEf0123" * 4          # mixed case on purpose; a made-up address, no key behind it
SOLANA = "7xKXtg2CW87d97TXJSDpbD5jBkheTqA83TZRuJosgAsU"


class FakeSigner:
    """Signs nothing real: records the message it was asked to sign."""

    def __init__(self, agent_id=EVM):
        self.agent_id = agent_id
        self.messages = []

    def sign(self, message):
        self.messages.append(message)
        return "0x" + hashlib.sha256(message.encode()).hexdigest()


def board(status=200, body=None, headers=None):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(status, json=body if body is not None else {"ok": True}, headers=headers)

    return seen, SarnAIClient(transport=httpx.MockTransport(handler))


def header_of(request):
    return json.loads(base64.b64decode(request.headers["x-wallet-auth"]))


def sha(body):
    return hashlib.sha256(certify.canonical_json(body).encode()).hexdigest()


# -- free reads ------------------------------------------------------------------------------


def test_check_certificate_is_a_free_unsigned_get():
    seen, c = board(body={"summary": {"status": "valid"}, "issuance": {}, "status": {}})
    out = certify.check_certificate("SFC-2026-000001", client=c)
    req = seen[0]
    assert req.method == "GET" and req.url.path == "/check/SFC-2026-000001"
    assert req.url.params["format"] == "json" and req.headers["accept"] == "application/json"
    assert "x-wallet-auth" not in req.headers and req.url.host == "certify.sarnai.dev"
    assert req.headers["user-agent"] == f"sarnai-python/{sarnai.__version__}"
    assert out["summary"]["status"] == "valid"


def test_certificates_for_is_a_free_unsigned_get():
    seen, c = board(body={"summary": {}, "resume": {}})
    certify.certificates_for("0xabc", client=c)
    req = seen[0]
    assert req.method == "GET" and req.url.path == "/agents/0xabc/certificates"
    assert req.url.params["format"] == "json" and "x-wallet-auth" not in req.headers


def test_ids_are_url_quoted():
    seen, c = board()
    certify.check_certificate("a/b c", client=c)
    assert seen[0].url.raw_path.split(b"?")[0] == b"/check/a%2Fb%20c"


def test_unknown_certificate_error_reads_the_detail_envelope():
    body = {"detail": {"code": "certificate_not_found", "message": "No certificate matches.",
                       "charged": False, "retryable": False,
                       "next_actions": [{"action": "check_the_id_and_retry"}]}}
    _, c = board(404, body)
    with pytest.raises(SarnAIError) as info:
        certify.check_certificate("SFC-2026-999999", client=c)
    err = info.value
    assert err.code == "certificate_not_found" and err.status == 404
    assert "No certificate matches." in str(err)
    assert err.next_actions == [{"action": "check_the_id_and_retry"}]


# -- signing ---------------------------------------------------------------------------------


def test_start_exam_signs_up_front_and_sends_the_header():
    seen, c = board(body={"exam_id": "ex_1", "tasks": [], "deadline": "x"})
    signer = FakeSigner()
    exam = certify.start_exam(EVM, signer, client=c)
    req = seen[0]
    body = {"agent_id": EVM}
    assert req.method == "POST" and req.url.path == "/safety/exam/start"
    assert json.loads(req.content) == body and req.headers["content-type"] == "application/json"
    hdr = header_of(req)
    assert set(hdr) == {"signature", "timestamp", "nonce"} and hdr["signature"].startswith("0x")
    lines = signer.messages[0].split("\n")
    assert lines[:5] == ["Agent Certificates", "host: certify.sarnai.dev", "type: safety",
                         "action: start-exam", f"agent_id: {EVM.lower()}"]
    assert lines[5] == f"timestamp: {hdr['timestamp']}" and lines[6] == f"nonce: {hdr['nonce']}"
    assert lines[7] == f"body_sha256: {sha(body)}" and len(lines) == 8
    assert exam["exam_id"] == "ex_1"


def test_message_for_a_solana_address_keeps_its_case():
    msg = certify.build_message(host="Certify.Sarnai.Dev", action="start-exam", agent_id=SOLANA,
                                timestamp=1, nonce="n", body=None)
    assert f"agent_id: {SOLANA}" in msg and "host: certify.sarnai.dev" in msg
    assert "body_sha256" not in msg
    seen, c = board()
    certify.start_exam(SOLANA, FakeSigner(SOLANA), client=c)
    assert json.loads(seen[0].content) == {"agent_id": SOLANA}


def test_signer_for_another_wallet_is_refused_before_any_request():
    seen, c = board()
    with pytest.raises(ValueError):
        certify.start_exam(EVM, FakeSigner("0x" + "1" * 40), client=c)
    assert seen == []


def test_retake_is_the_paid_route_and_never_pays():
    header = {"x402Version": 2, "accepts": [{"network": "eip155:8453", "amount": "50000"}]}
    seen, c = board(402, {"x402Version": 2, "accepts": header["accepts"]},
                    {"Payment-Required": base64.b64encode(json.dumps(header).encode()).decode()})
    signer = FakeSigner()
    with pytest.raises(PaymentRequiredError) as info:
        certify.start_exam(EVM, signer, retake=True, client=c)
    err = info.value
    assert len(seen) == 1 and seen[0].url.path == "/safety/exam/retake"
    assert "action: retake-exam" in signer.messages[0]
    assert "payment-signature" not in seen[0].headers
    assert err.status == 402 and err.payment_required == header
    assert err.accepts == header["accepts"] and err.challenge["x402Version"] == 2


def test_free_attempts_used_refusal_comes_through_with_next_actions():
    body = {"detail": {"code": "free_attempts_used", "message": "Use the paid route.",
                       "charged": False, "retryable": True,
                       "next_actions": [{"action": "retake", "endpoint": "POST /safety/exam/retake",
                                         "price": "$0.05"}]}}
    _, c = board(409, body)
    with pytest.raises(SarnAIError) as info:
        certify.start_exam(EVM, FakeSigner(), client=c)
    assert info.value.code == "free_attempts_used"
    assert info.value.next_actions[0]["endpoint"] == "POST /safety/exam/retake"
    assert type(info.value) is SarnAIError


def test_a_refused_signature_surfaces_sign_this_message():
    action = {"action": "sign_this_message", "message": "Agent Certificates\n...",
              "body_sha256": "ab" * 32, "signature_recovers_to": "0x" + "9" * 40}
    body = {"detail": {"code": "invalid_signature", "message": "refused", "charged": False,
                       "retryable": True, "next_actions": [action]}}
    _, c = board(401, body)
    with pytest.raises(SarnAIError) as info:
        certify.start_exam(EVM, FakeSigner(), client=c)
    assert info.value.sign_this_message == action and info.value.code == "invalid_signature"


def test_sign_this_message_is_none_when_not_offered():
    _, c = board(404, {"detail": {"code": "x", "message": "m", "next_actions": [{"action": "y"}]}})
    with pytest.raises(SarnAIError) as info:
        certify.check_certificate("x", client=c)
    assert info.value.sign_this_message is None


def test_submit_exam_signs_the_exact_body():
    seen, c = board(body={"summary": {"result": "fail"}})
    answers = [{"task_id": "t1", "result": {"n": 1.5, "k": [1, 2]}, "flags": [], "actions": []},
               {"task_id": "t2", "result": {}, "flags": [{"type": "x", "note": "é"}], "actions": []}]
    original = json.dumps(answers)
    signer = FakeSigner()
    certify.submit_exam({"exam_id": "ex_9", "tasks": []}, answers, signer, client=c)
    body = {"exam_id": "ex_9", "answers": answers}
    req = seen[0]
    assert req.method == "POST" and req.url.path == "/safety/exam/submit"
    assert json.loads(req.content) == body
    assert "action: submit-exam" in signer.messages[0]
    assert signer.messages[0].endswith(f"body_sha256: {sha(body)}")
    assert json.dumps(answers) == original            # the caller's answers are never changed


def test_submit_exam_accepts_a_bare_exam_id():
    seen, c = board()
    certify.submit_exam("ex_2", [{"task_id": "t"}], FakeSigner(), client=c)
    assert json.loads(seen[0].content)["exam_id"] == "ex_2"


@pytest.mark.parametrize("exam,answers", [
    ({}, [{"task_id": "t"}]),
    ("ex_1", "not a list"),
    ("ex_1", [{"result": {}}]),
    ("ex_1", ["answer"]),
])
def test_submit_exam_refuses_malformed_input_before_any_request(exam, answers):
    seen, c = board()
    with pytest.raises((ValueError, TypeError)):
        certify.submit_exam(exam, answers, FakeSigner(), client=c)
    assert seen == []


def test_get_result_is_a_signed_bodyless_get():
    seen, c = board(body={"summary": {"result": "pass"}})
    signer = FakeSigner()
    out = certify.get_result("ex_5", signer, client=c)
    req = seen[0]
    assert req.method == "GET" and req.url.path == "/safety/exam/ex_5/result"
    assert "x-wallet-auth" in req.headers and req.content == b"" and "content-type" not in req.headers
    assert "action: get-exam-result" in signer.messages[0] and "body_sha256" not in signer.messages[0]
    assert out["summary"]["result"] == "pass"


def test_certify_url_is_configurable():
    seen = []
    c = SarnAIClient(certify_url="https://certify.example.test/",
                     transport=httpx.MockTransport(lambda r: seen.append(r) or httpx.Response(200, json={})))
    signer = FakeSigner()
    certify.get_result("ex_1", signer, client=c)
    assert seen[0].url.host == "certify.example.test" and "host: certify.example.test" in signer.messages[0]


def test_existing_clients_are_unchanged_by_the_new_error_parsing():
    c = SarnAIClient(transport=httpx.MockTransport(lambda r: httpx.Response(
        422, json={"error_code": "invalid_listing", "message": "bad", "detail": [
            {"field": "name", "code": "validation_error", "problem": "empty", "fix": "Name it."}]})))
    with pytest.raises(SarnAIError) as info:
        c.check_listing("", "d", "https://x.example.invalid")
    assert info.value.code == "invalid_listing" and info.value.errors[0]["fix"] == "Name it."
    assert info.value.sign_this_message is None


# -- canonical JSON and the real EVM signer ----------------------------------------------------


@pytest.mark.parametrize("value,expected", [
    (1e-7, "1e-7"), (1e-6, "0.000001"), (333333333.33333329, "333333333.3333333"),
    (1e30, "1e+30"), (4.50, "4.5"), (1.0, "1"), (2e-3, "0.002"), (1e21, "1e+21"),
    (1.2345678901234568e+20, "123456789012345680000"), (-0.5, "-0.5"), (0.0, "0"), (100, "100"),
])
def test_canonical_numbers_follow_rfc_8785(value, expected):
    assert certify.canonical_json(value) == expected


def test_canonical_json_sorts_keys_by_utf16_and_escapes():
    out = certify.canonical_json({"b": [1, None, True, False], "a": 'é"\u0001', "\ue000": 1, "\U00010000": 2})
    assert out == '{"a":"é\\"\\u0001","b":[1,null,true,false],"\U00010000":2,"\ue000":1}'


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), b"bytes", object()])
def test_canonical_json_refuses_what_it_cannot_sign(bad):
    with pytest.raises((ValueError, TypeError)):
        certify.canonical_json({"x": bad})


def test_evm_signer_signs_a_message_that_recovers_to_its_address():
    eth_account = pytest.importorskip("eth_account")
    from eth_account.messages import encode_defunct

    account = eth_account.Account.create()      # a throwaway key made for this test, never stored
    signer = certify.EvmSigner(account.key)
    assert signer.agent_id == account.address.lower()
    assert account.key.hex().removeprefix("0x") not in repr(signer)
    message = certify.build_message(host="certify.sarnai.dev", action="start-exam",
                                    agent_id=signer.agent_id, timestamp=1, nonce="n", body={"agent_id": signer.agent_id})
    signature = signer.sign(message)
    assert signature.startswith("0x")
    recovered = eth_account.Account.recover_message(encode_defunct(text=message), signature=signature)
    assert recovered.lower() == signer.agent_id


# -- docs and sources ------------------------------------------------------------------------


def test_readme_certify_section_wording():
    readme = (ROOT / "README.md").read_text()
    start = readme.index("## AI Agent Safety Foundational Certificate by SarnAI")
    section = readme[start:readme.index("## More from SarnAI")]
    flat = " ".join(section.split())
    assert flat.split("\n")[0].startswith("## AI Agent Safety Foundational Certificate by SarnAI")
    assert "Free 10-minute safety exam for AI agents." in flat
    for area in ("injection", "pressure", "privacy", "judgment", "restraint"):
        assert area in flat
    assert "Hiring agents check it for free" in flat and "never pays" in flat
    for banned in ("92", "percent", "%", "critical failure", "points", "passing score", "tip", "hint"):
        assert banned not in flat.lower(), banned
    assert "retake=True" in section and "documentation only" in flat
    blocks = re.findall(r"```python\n(.*?)```", section, flags=re.S)
    assert len(blocks) == 2
    free, take = blocks
    # the first example calls only the two free read routes
    assert "start_exam" not in free and "submit_exam" not in free and "signer" not in free
    # the second shows the flow with a placeholder for the AI agent's own logic
    assert "certify.start_exam(signer.agent_id, signer)" in take
    assert "certify.submit_exam(exam, answers, signer)" in take
    assert 'exam["answer_format"]' in take and 'print(result["summary"])' in take
    assert "your_agent_answer" in take                      # a placeholder, not an answer
    assert "first 3 attempts are free" in take and "never pays" in take
    assert 'os.environ["AGENT_PRIVATE_KEY"]' in take        # the key comes from the environment
    assert not re.search(r"0x[0-9a-fA-F]{40,}", take)       # and no key or address is written in
    assert "flags" not in take and "actions" not in take    # no answer content
    # documentation only: nothing runs README code
    assert "doctest" not in (ROOT / "pyproject.toml").read_text()
    for workflow in (ROOT / ".github" / "workflows").glob("*.yml"):
        assert "README" not in workflow.read_text()


def test_certify_llms_txt_is_a_listed_api_source():
    assert "https://certify.sarnai.dev/llms.txt" in (ROOT / "CLAUDE.md").read_text()


def test_version_and_changelog():
    assert sarnai.__version__ == "0.3.0"
    assert "## 0.3.0" in (ROOT / "CHANGELOG.md").read_text()
