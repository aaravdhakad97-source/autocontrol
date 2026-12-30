"""Website design: the style fits the business, photos are real, made-up picture links are repaired."""
import asyncio

import httpx
import pytest

from app.engine import design


def _photo(name: str, **over):
    return {"url": f"https://cdn.stocksnap.io/img-thumbs/960w/{name}.jpg", "width": 4000, "height": 2600,
            "title": f"Dog {name}", "creator": "Matthew Henry", "tags": [{"name": "dog"}, {"name": "pet"}]} | over


def _client(results, calls=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request)
        return httpx.Response(200, json={"results": results})
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.fixture(autouse=True)
def _no_photo_keys(monkeypatch):
    for name in ("PEXELS_API_KEY", "UNSPLASH_ACCESS_KEY", "SITE_PHOTOS"):
        monkeypatch.setenv(name, "")
    design._PHOTO_CACHE.clear()
    yield
    design._PHOTO_CACHE.clear()


@pytest.mark.parametrize("prompt,key", [
    ("make me a website for my dog grooming shop in jaipur, people should be able to see prices and book", "bold-pop"),
    ("website for a law firm in Delhi", "editorial"),
    ("a site for our mountain guesthouse and trekking tours", "outdoors"),
    ("landing page for my repair service", "soft-modern"),
])
def test_style_fits_the_business(prompt, key):
    assert design.pick(prompt).key == key


def test_photo_search_is_about_the_subject():
    assert design.photo_query("make me a website for my dog grooming shop in jaipur, people should book") == "dog grooming"
    assert design.photo_queries("website for my bakery", ["fresh bread!!", "bakery"])[:2] == ["fresh bread", "bakery"]


def test_openverse_keeps_only_fitting_stock_photos():
    calls: list[httpx.Request] = []
    results = [_photo("A"), _photo("B", title="Dog B painting"), _photo("C", width=500),
               _photo("D", url="https://evil.example/d.jpg"), _photo("E", title="Car", tags=[{"name": "road"}])]

    async def go():
        async with _client(results, calls) as http:
            first = await design.find_photos(http, "website for my dog shop")
            await design.find_photos(http, "website for my dog shop")
            return first

    photos = asyncio.run(go())
    assert [p["url"].rsplit("/", 1)[1] for p in photos] == ["A.jpg"]
    assert photos[0]["credit"] == "Matthew Henry / StockSnap"
    assert len(calls) == 2  # "dog" and "puppy", once each: the second search came from the cache
    assert calls[0].url.params["license"] == "cc0,pdm"


def test_photos_off_or_service_down(monkeypatch):
    async def go():
        down = httpx.MockTransport(lambda request: httpx.Response(503))
        async with httpx.AsyncClient(transport=down) as http:
            return await design.find_photos(http, "website for my dog shop")

    assert asyncio.run(go()) == []
    monkeypatch.setenv("SITE_PHOTOS", "off")
    assert design.photo_provider() == "off"


def test_made_up_images_are_replaced_but_the_users_stay():
    photos = [{"url": "https://cdn.stocksnap.io/a.jpg", "alt": "dog", "credit": "x"}]
    html = ('<img src="https://images.unsplash.com/made-up" alt="x"><img src="https://cdn.stocksnap.io/a.jpg" alt="y">'
            '<img src="https://mysite.in/logo.png" alt="logo"><div style="background:url(https://fake.example/b.jpg)"></div>')
    fixed, swapped = design.fix_images(html, photos, "use my logo https://mysite.in/logo.png")
    assert swapped == 2
    assert "made-up" not in fixed and "fake.example" not in fixed
    assert "https://mysite.in/logo.png" in fixed
    without, _ = design.fix_images('<img src="https://fake.example/b.jpg" alt="">', [])
    assert "data:image/svg+xml" in without

async def test_a_page_that_was_cut_off_is_continued():
    from types import SimpleNamespace

    from app.engine import strategies
    from app.engine.executor import ExecResult
    from app.providers.base import GenerateRequest, Usage

    model = SimpleNamespace(id="m", display_name="M")

    def result(text: str, finish: str) -> ExecResult:
        return ExecResult(text, model, "", finish, 1, 1, 1, Usage(1, 1), 0.0)

    asked = []

    class FakeExecutor:
        async def run(self, req, pool, **_):
            asked.append(req)
            return result("<p>second part</p></body></html>\n```", "stop")

    ctx = SimpleNamespace(remaining=lambda: 300, stopped=False)
    em = SimpleNamespace(step=lambda *a, **k: None)
    req = GenerateRequest(messages=[{"role": "user", "content": "build"}])
    cut = result("Here it is.\n```html\n<!DOCTYPE html><html><body><p>first</p><p>second part", "length")
    done = await strategies._finish_page(ctx, em, FakeExecutor(), req, cut, [], solo=True)
    html = strategies.site.extract_html(done.text)
    assert html.endswith("</html>") and html.count("first") == 1 and done.finish_reason == "stop"
    assert asked[0].messages[-1]["content"].startswith("Your reply stopped")
    whole = result("```html\n<!DOCTYPE html><html></html>\n```", "stop")
    assert await strategies._finish_page(ctx, em, FakeExecutor(), req, whole, [], solo=True) is whole
    assert len(asked) == 1  # a complete page isn't touched


def test_photo_search_knows_what_to_show_for_unusual_businesses():
    queries = design.photo_queries("i have a small homestay in manali with 4 rooms, mountain view")
    assert "cabin" in queries and "mountain" in queries


async def test_empty_accounts_are_found_out_before_anyone_waits(monkeypatch):
    from app.providers.base import ModelSpec, ProviderError, ProviderSpec
    from app.providers.health import health
    from app.providers.registry import Registry

    reg = Registry()
    spec = ProviderSpec(id="probe-x", name="X", kind="openai_compat", base_url="https://x.test", env_keys=(), models=[])
    model = ModelSpec(id="probe-x/a", provider_id="probe-x", api_name="a", display_name="A", quality={"chat": 0.9},
                      price_in=1, price_out=2, context_window=8_000, max_output=4_000, speed_tps=50, ttft_ms=900,
                      tier="free", capabilities=frozenset({"text"}))
    calls = []

    class Adapter:
        async def generate(self, model, req, key):
            calls.append(model.id)
            raise ProviderError("payment", "out of credit")
            yield  # pragma: no cover

    reg.providers, reg.models, reg.adapters = {"probe-x": spec}, {model.id: model}, {"probe-x": Adapter()}
    reg.keys.set_keys("probe-x", [("k1", "K", "secret", "env")])
    remembered = []
    monkeypatch.setattr(reg, "remember_quota", lambda key, scope, kind="quota": remembered.append(key.id))
    await reg.probe_accounts()
    assert calls == ["probe-x/a"] and remembered == ["k1"] and not reg.keys.has_usable("probe-x")
    await reg.probe_accounts()
    assert len(calls) == 1  # not asked again within the hour
    health.providers.pop("probe-x", None)

def test_centred_paragraphs_get_centred_boxes():
    page = "<html><head><style>p{max-width:65ch}.c{text-align:center}</style></head><body><p>x</p></body></html>"
    fixed = design.fix_layout(page)
    assert "marginInline" in fixed and design.fix_layout(fixed) == fixed
    plain = "<html><body><p>x</p></body></html>"
    assert design.fix_layout(plain) == plain