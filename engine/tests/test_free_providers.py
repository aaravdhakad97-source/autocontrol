"""The free-tier providers are registered, and Cloudflare's account id is put into its address safely."""
from __future__ import annotations

import pytest

from app.providers.catalog import CLOUD_BY_ID, FREE_TIER_PROVIDERS
from app.providers.registry import Registry


def test_ten_free_providers_are_in_the_catalog():
    ids = {p.id for p in FREE_TIER_PROVIDERS}
    assert len(ids) == 10
    for spec in FREE_TIER_PROVIDERS:
        assert CLOUD_BY_ID[spec.id] is spec
        assert spec.kind == "openai_compat" and spec.base_url.startswith("https://")
        assert spec.env_keys and all(name.isupper() for name in spec.env_keys)
        assert spec.models or spec.discover  # either curated models, or listed from the account


@pytest.mark.parametrize("account", ["", "your-account-id", "abc/../../evil", "x.evil.com", "a" * 65])
def test_cloudflare_needs_a_plain_account_id(monkeypatch, account):
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", account)
    assert Registry()._filled(CLOUD_BY_ID["cloudflare"]) is None


def test_cloudflare_address_gets_the_account_id(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "0123456789abcdef0123456789abcdef")
    registry = Registry()
    filled = registry._filled(CLOUD_BY_ID["cloudflare"])
    assert filled is not None
    assert filled.base_url == "https://api.cloudflare.com/client/v4/accounts/0123456789abcdef0123456789abcdef/ai/v1"
    assert "{" in CLOUD_BY_ID["cloudflare"].base_url  # the catalog entry itself is untouched
    assert registry._filled(CLOUD_BY_ID["cloudflare"]) is filled  # reused, so its adapter isn't rebuilt
