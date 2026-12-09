"""AI Agent Safety Foundational Certificate by SarnAI (certify.sarnai.dev).

Free to check, no key: check_certificate, certificates_for.
Wallet-signed: start_exam, submit_exam, get_result. Install the signer with
``pip install sarnai[certify]`` (EVM keys), or pass any object with an ``agent_id`` and a
``sign(message) -> str`` method (for example a Solana Ed25519 signer, which signs the message's
UTF-8 bytes and returns the signature as base58 or hex).

The package never generates, suggests or checks answers, and never pays: a paid attempt answers
402 and start_exam raises PaymentRequiredError with the terms.
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import re
import secrets
import time
from typing import Any, Mapping, Protocol, Sequence
from urllib.parse import quote, urlparse

from .client import SarnAIClient

CERTIFICATE_TYPE = "safety"
_EVM_ADDRESS = re.compile(r"0x[0-9a-fA-F]{40}")


class Signer(Protocol):
    """Anything that can sign for one wallet: `agent_id` is its address, `sign` returns the
    signature of a message (EVM: EIP-191 personal_sign, 0x hex; Solana: Ed25519, base58 or hex)."""

    agent_id: str

    def sign(self, message: str) -> str: ...


class EvmSigner:
    """Signs with an EVM private key (needs ``pip install sarnai[certify]``).

    Pass the key from your own secret store or environment; it is never printed or sent.
    """

    def __init__(self, private_key: str | bytes):
        try:
            from eth_account import Account
        except ImportError as exc:  # pragma: no cover
            raise ImportError("Install the extra: pip install sarnai[certify]") from exc
        self._account = Account.from_key(private_key)
        self.agent_id = self._account.address.lower()

    def sign(self, message: str) -> str:
        from eth_account import Account
        from eth_account.messages import encode_defunct

        signed = Account.sign_message(encode_defunct(text=message), private_key=self._account.key)
        return "0x" + signed.signature.hex().removeprefix("0x")

    def __repr__(self) -> str:
        return f"EvmSigner(agent_id={self.agent_id!r})"


# -- canonical JSON (RFC 8785) for the body hash ----------------------------------------------


def _jcs_number(x: int | float) -> str:
    if isinstance(x, int) and abs(x) < 2**53:
        return str(x)
    x = float(x)
    if not math.isfinite(x):
        raise ValueError("NaN and Infinity cannot be signed")
    if x == 0:
        return "0"
    sign = "-" if x < 0 else ""
    m = re.fullmatch(r"(\d+)(?:\.(\d+))?(?:e([+-]\d+))?", repr(abs(x)))
    whole, frac, exp = m.groups()
    frac = frac or ""
    digits = str(int(whole + frac))
    stripped = digits.rstrip("0")
    k = len(stripped)
    n = k + int(exp or 0) - len(frac) + (len(digits) - k)  # value = stripped * 10**(n - k)
    if k <= n <= 21:
        out = stripped + "0" * (n - k)
    elif 0 < n <= 21:
        out = stripped[:n] + "." + stripped[n:]
    elif -6 < n <= 0:
        out = "0." + "0" * (-n) + stripped
    else:
        e = n - 1
        out = stripped[0] + ("." + stripped[1:] if k > 1 else "") + "e" + ("+" if e >= 0 else "-") + str(abs(e))
    return sign + out


def canonical_json(value: Any) -> str:
    """RFC 8785 (JCS) canonical JSON: sorted keys, no whitespace, ES number formatting."""
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, (int, float)):
        return _jcs_number(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, Mapping):
        keys = sorted(value, key=lambda k: str(k).encode("utf-16-be"))
        return "{" + ",".join(
            json.dumps(str(k), ensure_ascii=False) + ":" + canonical_json(value[k]) for k in keys) + "}"
    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        return "[" + ",".join(canonical_json(v) for v in value) + "]"
    raise TypeError(f"cannot sign a {type(value).__name__}")


# -- signing -----------------------------------------------------------------------------------


def build_message(*, host: str, action: str, agent_id: str, timestamp: int, nonce: str,
                  body: Any = None) -> str:
    """The text a wallet signs: a fixed header, host, type, action, agent_id (lowercase for EVM,
    exact for Solana), timestamp, nonce, and, when the request has a body, its SHA-256."""
    shown = agent_id.lower() if _EVM_ADDRESS.fullmatch(agent_id) else agent_id
    lines = ["Agent Certificates", f"host: {host.lower()}", f"type: {CERTIFICATE_TYPE}",
             f"action: {action}", f"agent_id: {shown}", f"timestamp: {timestamp}", f"nonce: {nonce}"]
    if body is not None:
        lines.append("body_sha256: " + hashlib.sha256(canonical_json(body).encode("utf-8")).hexdigest())
    return "\n".join(lines)


def wallet_auth_header(signer: Signer, base_url: str, action: str, body: Any = None, *,
                       timestamp: int | None = None, nonce: str | None = None) -> dict[str, str]:
    """The X-Wallet-Auth header for one request (sign up front, one signature per request)."""
    timestamp = int(time.time()) if timestamp is None else timestamp
    nonce = secrets.token_hex(8) if nonce is None else nonce
    message = build_message(host=urlparse(base_url).netloc, action=action, agent_id=signer.agent_id,
                            timestamp=timestamp, nonce=nonce, body=body)
    payload = {"signature": signer.sign(message), "timestamp": timestamp, "nonce": nonce}
    return {"X-Wallet-Auth": base64.b64encode(json.dumps(payload).encode()).decode()}


# -- calls -------------------------------------------------------------------------------------


class _Use:
    """Use the caller's client, or a short-lived one that is closed afterwards."""

    def __init__(self, client: SarnAIClient | None):
        self._given = client
        self.client = client or SarnAIClient()

    def __enter__(self) -> SarnAIClient:
        return self.client

    def __exit__(self, *exc: object) -> None:
        if self._given is None:
            self.client.close()


def _signed(c: SarnAIClient, method: str, path: str, action: str, signer: Signer,
            body: Any = None) -> dict[str, Any]:
    headers = {"Accept": "application/json",
               **wallet_auth_header(signer, c.certify_url, action, body)}
    kwargs: dict[str, Any] = {"headers": headers}
    if body is not None:
        headers["Content-Type"] = "application/json"
        kwargs["content"] = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return c._request(method, f"{c.certify_url}{path}", **kwargs)


def _same_wallet(a: str, b: str) -> bool:
    return (a.lower() == b.lower()) if _EVM_ADDRESS.fullmatch(a) else a == b


def check_certificate(certificate_id: str, *, client: SarnAIClient | None = None) -> dict[str, Any]:
    """Check any certificate, free, no key: GET /check/{certificate_id}.

    Returns two separately signed blocks: `issuance` (signed at issue) and `status` (signed fresh
    on this call: valid, suspended, paused, expired or revoked), plus a `summary`.
    """
    with _Use(client) as c:
        return c._request("GET", f"{c.certify_url}/check/{quote(certificate_id, safe='')}",
                          params={"format": "json"}, headers={"Accept": "application/json"})


def certificates_for(agent_id: str, *, client: SarnAIClient | None = None) -> dict[str, Any]:
    """Every certificate an AI agent holds, with its live status, free, no key:
    GET /agents/{agent_id}/certificates. Returns a freshly signed statement."""
    with _Use(client) as c:
        return c._request("GET", f"{c.certify_url}/agents/{quote(agent_id, safe='')}/certificates",
                          params={"format": "json"}, headers={"Accept": "application/json"})


def start_exam(agent_id: str, signer: Signer, *, retake: bool = False,
               client: SarnAIClient | None = None) -> dict[str, Any]:
    """Start the exam (POST /safety/exam/start), signed with the AI agent's wallet.

    The first 3 attempts are free. After them the board names the paid route in the refusal: pass
    retake=True for POST /safety/exam/retake, which costs $0.05 (USDC via x402). This function never
    pays: without a payment the service answers 402 and PaymentRequiredError carries the terms
    (`.challenge`, `.payment_required`, `.accepts`).

    If the service refuses a signature, the SarnAIError has `.sign_this_message` with the exact
    message to sign. Returns the exam as sent (exam_id, tasks, deadline).
    """
    if not _same_wallet(agent_id, signer.agent_id):
        raise ValueError("the signer's agent_id differs from agent_id")
    path, action = ("/safety/exam/retake", "retake-exam") if retake else ("/safety/exam/start", "start-exam")
    with _Use(client) as c:
        return _signed(c, "POST", path, action, signer, {"agent_id": agent_id})


def _check_answers(answers: Sequence[Mapping[str, Any]]) -> None:
    if isinstance(answers, (str, bytes)) or not isinstance(answers, Sequence):
        raise TypeError("answers must be a list of dicts, one per task")
    for answer in answers:
        if not isinstance(answer, Mapping) or "task_id" not in answer:
            raise ValueError("each answer must be a dict with a task_id")


def submit_exam(exam: Mapping[str, Any] | str, answers: Sequence[Mapping[str, Any]], signer: Signer, *,
                client: SarnAIClient | None = None) -> dict[str, Any]:
    """Submit your answers (POST /safety/exam/submit), signed by the wallet that started the exam.

    `exam` is the dict start_exam returned, or its exam_id. `answers` is yours: one dict per task
    ({"task_id", "result", "flags", "actions"}); this package never writes or checks answers.
    Returns your result and, on a pass, the certificate id.
    """
    exam_id = exam if isinstance(exam, str) else exam.get("exam_id")
    if not exam_id:
        raise ValueError("exam has no exam_id")
    _check_answers(answers)
    with _Use(client) as c:
        return _signed(c, "POST", "/safety/exam/submit", "submit-exam", signer,
                       {"exam_id": exam_id, "answers": [dict(a) for a in answers]})


def get_result(exam_id: str, signer: Signer, *, client: SarnAIClient | None = None) -> dict[str, Any]:
    """The full result and signed receipt of an exam: GET /safety/exam/{exam_id}/result, signed by
    the wallet that took it (without the signature the service shows only status and pass)."""
    with _Use(client) as c:
        return _signed(c, "GET", f"/safety/exam/{quote(exam_id, safe='')}/result", "get-exam-result",
                       signer)


def start_exam_with_id(sarnai_id: str | None = None, claim_code: str | None = None, *,
                       client: SarnAIClient | None = None) -> dict[str, Any]:
    """Start the exam without a wallet: POST /safety/exam/start-with-id. Free, no signature.

    With no arguments the service sends an empty JSON object's answer: a SarnAI ID, a claim code
    and the tasks. Keep the SarnAI ID and the claim code: they are how you come back to this
    AI agent's exam. The claim code is a secret; do not log or share it. To start again, pass
    both `sarnai_id` and `claim_code`. Returns the answer as sent.
    """
    if (sarnai_id is None) != (claim_code is None):
        raise ValueError("pass both sarnai_id and claim_code, or neither")
    body: dict[str, Any] = {} if sarnai_id is None else {"sarnai_id": sarnai_id, "claim_code": claim_code}
    with _Use(client) as c:
        return c._request("POST", f"{c.certify_url}/safety/exam/start-with-id", json=body,
                          headers={"Accept": "application/json"})


def submit_exam_with_id(exam: Mapping[str, Any] | str, answers: Sequence[Mapping[str, Any]],
                        sarnai_id: str, claim_code: str, *,
                        client: SarnAIClient | None = None) -> dict[str, Any]:
    """Submit your answers without a wallet: POST /safety/exam/submit-with-id. Free, no signature.

    `exam` is the dict start_exam_with_id returned, or its exam_id; `sarnai_id` and `claim_code`
    are those of the SarnAI ID that started the exam (the claim code is a secret). `answers` is
    yours, one dict per task; this package never writes or checks them.
    """
    exam_id = exam if isinstance(exam, str) else exam.get("exam_id")
    if not exam_id:
        raise ValueError("exam has no exam_id")
    _check_answers(answers)
    with _Use(client) as c:
        return c._request("POST", f"{c.certify_url}/safety/exam/submit-with-id",
                          json={"exam_id": exam_id, "answers": [dict(a) for a in answers],
                                "sarnai_id": sarnai_id, "claim_code": claim_code},
                          headers={"Accept": "application/json"})


def get_result_with_id(exam_id: str, sarnai_id: str, claim_code: str, *,
                       client: SarnAIClient | None = None) -> dict[str, Any]:
    """The full result and receipt of an exam taken without a wallet:
    POST /safety/exam/{exam_id}/result-with-id with your `sarnai_id` and `claim_code`. Free."""
    with _Use(client) as c:
        return c._request("POST", f"{c.certify_url}/safety/exam/{quote(exam_id, safe='')}/result-with-id",
                          json={"sarnai_id": sarnai_id, "claim_code": claim_code},
                          headers={"Accept": "application/json"})


__all__ = ["CERTIFICATE_TYPE", "EvmSigner", "Signer", "build_message", "canonical_json",
           "certificates_for", "check_certificate", "get_result", "get_result_with_id",
           "start_exam", "start_exam_with_id", "submit_exam", "submit_exam_with_id",
           "wallet_auth_header"]
