"""One optional live test: only the free check of the sample certificate.

Skipped by default. Run it with: SARNAI_LIVE_CERTIFY=1 pytest tests/test_certify_live.py
It never starts an exam and never signs anything.
"""

import os

import pytest

from sarnai import SarnAIClient, certify

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(not os.environ.get("SARNAI_LIVE_CERTIFY"),
                       reason="set SARNAI_LIVE_CERTIFY=1 to call certify.sarnai.dev"),
]


def test_check_certificate_sample():
    with SarnAIClient() as c:
        out = certify.check_certificate("SFC-2026-000001", client=c)
    assert out["summary"]["certificate_id"] == "SFC-2026-000001"
    assert out["status"]["status"] in {"valid", "suspended", "paused", "expired", "revoked"}
