"""Activate sell prices for every Top Billing model: TB cost × PRICING_MARKUP.

Reads live pricing from Top Billing's /v1/models, matches our catalogue rows by
model name, creates a new active ModelPrice version and writes an audit row for
each change. Never prints credentials.
"""

import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, r"C:\Users\jashw\OneDrive\resume\PROJECT AI\AI PROVIDER PLATFROM\ai-provider-gateway\backend")

import httpx  # noqa: E402
from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

import app.models  # noqa: F401,E402
from app.core.config import settings  # noqa: E402
from app.models import Model, Provider  # noqa: E402
from app.services import audit as audit_service  # noqa: E402
from app.services import pricing as pricing_service  # noqa: E402

TMP = Path(r"C:\Users\jashw\AppData\Local\Temp\opencode\pg-run")
uri = (TMP / "uri.txt").read_text(encoding="utf-8").strip()
assert "gateway_demo_test" in uri and "127.0.0.1" in uri

key = settings.tb_api_key.get_secret_value()
response = httpx.get(settings.tb_base_url.rstrip("/") + "/models", headers={"Authorization": f"Bearer {key}"}, timeout=60)
response.raise_for_status()
items = response.json().get("data") or []
costs: dict[str, dict] = {}
for item in items:
    pricing = item.get("pricing") or {}
    if pricing.get("input_per_million") is None or pricing.get("output_per_million") is None:
        continue
    costs[item["id"]] = pricing

markup = Decimal(str(settings.pricing_markup))
engine = create_engine(uri)
Session = sessionmaker(bind=engine, expire_on_commit=False)
configured = skipped = free = 0

with Session() as session:
    providers = session.scalars(select(Provider).where(Provider.provider_type == "top_billing")).all()
    models: list[Model] = []
    for provider in providers:
        models.extend(session.scalars(select(Model).where(Model.provider_id == provider.id)).all())
    for model in models:
        pricing = costs.get(model.model_name)
        if pricing is None:
            skipped += 1
            continue
        input_cost = Decimal(str(pricing["input_per_million"]))
        output_cost = Decimal(str(pricing["output_per_million"]))
        if input_cost == 0 and output_cost == 0:
            free += 1
        price = pricing_service.configure_model_price(
            session,
            model_id=model.id,
            input_price_per_million=(input_cost * markup).quantize(Decimal("0.000001")),
            output_price_per_million=(output_cost * markup).quantize(Decimal("0.000001")),
            currency=pricing.get("currency") or "INR",
            provider_input_cost_per_million=input_cost,
            provider_output_cost_per_million=output_cost,
        )
        audit_service.record_audit(
            session,
            actor=None,
            action="pricing.configure",
            target_type="model",
            target_id=str(model.id),
            after={
                "model_name": model.model_name,
                "currency": price.currency,
                "input_price_per_million": str(price.input_price_per_million),
                "output_price_per_million": str(price.output_price_per_million),
                "version": price.version,
                "via": "scripts.activate_topbilling_prices",
            },
        )
        session.commit()
        configured += 1

print(f"priced {configured} Top Billing models (markup {markup}), free {free}, skipped {skipped} without TB cost data")
engine.dispose()
