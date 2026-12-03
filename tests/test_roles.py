import re

import pytest
from pydantic import BaseModel

from hedge.agents import roles
from hedge.models import Asset
from tests.conftest import make_df

@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    from hedge.analysis import fundamentals
    monkeypatch.setattr(fundamentals, "metrics", lambda symbol, market: {"per": 10.0})
    from hedge.agents import tokenomics
    monkeypatch.setattr(tokenomics, "tokenomics_view", lambda symbol, *, job, now=None: tokenomics.TokenomicsView(
        utility="Gas jaringan", score=6))


TEK = [{"kind": "teknikal", "ref": "tren naik"}]
FORBIDDEN = re.compile(r"^(price|harga|entry|tp\d*|sl|target|stop)$")


def all_fields(model, seen=None):
    seen = seen or set()
    if model in seen:
        return []
    seen.add(model)
    names = []
    for name, f in model.model_fields.items():
        names.append(name)
        ann = f.annotation
        for sub in getattr(ann, "__args__", ()) + (ann,):
            if isinstance(sub, type) and issubclass(sub, BaseModel):
                names += all_fields(sub, seen)
    return names


def test_schemas_have_no_price_fields():
    for schema in roles.ALL_SCHEMAS:
        for name in all_fields(schema):
            for token in name.lower().split("_"):
                assert not FORBIDDEN.match(token), f"{schema.__name__}.{name}"


def up_df(n=80):
    closes = [100 + i for i in range(n)]
    return make_df(closes, highs=[c + 0.5 for c in closes], lows=[c - 1 for c in closes], volumes=[1e9] * n)


def flat_df(n=80):
    return make_df([100.0] * n, highs=[105.0] * n, lows=[95.0] * n, volumes=[1e9] * n)


class FakeAsk:
    """Memalsukan ask_json: merespons per skema, mencatat simbol yang dikirim."""

    def __init__(self, quality, conviction=8, n_picks=None):
        self.quality = quality
        self.conviction = conviction
        self.n_picks = n_picks
        self.calls = []

    def __call__(self, system, user, schema):
        import json
        data = json.loads(user)
        items = data.get("kandidat", [])
        syms = [i["symbol"] for i in items]
        self.calls.append((schema.__name__, syms))
        if schema is roles.TechViews:
            return roles.TechViews(views=[roles.TechView(symbol=s, style="swing", quality=self.quality[s], notes="ok")
                                          for s in syms])
        if schema is roles.FundViews:
            return roles.FundViews(views=[roles.FundView(symbol=s, score=6, notes="ok", personas={"buffett": "ok"})
                                          for s in syms])
        if schema is roles.Arguments:
            return roles.Arguments(arguments=[roles.Argument(symbol=s, argument="arg") for s in syms])
        if schema is roles.CioPicks:
            picks = syms if self.n_picks is None else syms[: self.n_picks]
            return roles.CioPicks(picks=[roles.CioPick(symbol=s, conviction=self.conviction, thesis="tesis", reasons=TEK)
                                         for s in picks])
        raise AssertionError(schema)


def cands(n, df_fn=up_df, market="US"):
    return [(Asset(symbol=f"S{i}", market=market, tier="L1"), df_fn()) for i in range(n)]


def test_low_quality_excluded_from_debate(monkeypatch):
    fake = FakeAsk(quality={"S0": 8, "S1": 5})
    monkeypatch.setattr(roles, "ask_json", fake)
    roles.analyze_market("US", "normal", cands(2))
    debated = [syms for name, syms in fake.calls if name == "Arguments"]
    assert debated and all(syms == ["S0"] for syms in debated)


def test_cio_capped_at_3_and_1_when_bertahan(monkeypatch):
    fake = FakeAsk(quality={f"S{i}": 8 for i in range(5)})
    monkeypatch.setattr(roles, "ask_json", fake)
    assert len(roles.analyze_market("US", "normal", cands(5))) == 3
    assert len(roles.analyze_market("US", "bertahan", cands(5))) == 1


def test_candidate_without_levels_never_reaches_cio(monkeypatch):
    fake = FakeAsk(quality={"S0": 8, "S1": 8})
    monkeypatch.setattr(roles, "ask_json", fake)
    c = [(Asset(symbol="S0", market="US", tier="L1"), up_df()),
         (Asset(symbol="S1", market="US", tier="L1"), flat_df())]  # flat: RR terlalu kecil → tanpa level
    out = roles.analyze_market("US", "normal", c)
    cio_syms = [syms for name, syms in fake.calls if name == "CioPicks"]
    assert cio_syms == [["S0"]]
    assert [r.asset.symbol for r in out] == ["S0"]
    assert out[0].levels is not None


def test_cio_ignores_unknown_symbols(monkeypatch):
    def ask(system, user, schema):
        if schema is roles.TechViews:
            return roles.TechViews(views=[roles.TechView(symbol="S0", style="swing", quality=9, notes="")])
        if schema is roles.FundViews:
            return roles.FundViews(views=[])
        if schema is roles.Arguments:
            return roles.Arguments(arguments=[])
        return roles.CioPicks(picks=[roles.CioPick(symbol="HALU", conviction=9, thesis="x", reasons=TEK),
                                     roles.CioPick(symbol="S0", conviction=9, thesis="y", reasons=TEK)])
    monkeypatch.setattr(roles, "ask_json", ask)
    out = roles.analyze_market("US", "normal", cands(1))
    assert [r.asset.symbol for r in out] == ["S0"]


def test_crypto_skips_fundamentals(monkeypatch):
    fake = FakeAsk(quality={"S0": 8})
    monkeypatch.setattr(roles, "ask_json", fake)
    out = roles.analyze_market("CRYPTO", "normal", cands(1, market="CRYPTO"))
    assert "FundViews" not in [n for n, _ in fake.calls]
    assert out[0].tokenomics["utility"] == "Gas jaringan"  # fundamental crypto = tokenomics


def test_prompts_exist_and_forbid_prices():
    for name in ("macro", "technical", "fundamental", "bull", "bear", "cio"):
        text = roles.load_prompt(name)
        assert "bahasa Indonesia" in text
        assert "angka harga" in text
