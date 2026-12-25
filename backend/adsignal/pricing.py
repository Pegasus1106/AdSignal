"""Server-side order pricing. Browser-supplied prices are never trusted."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from .config import AdvertiserConfig

CENT = Decimal("0.01")


def money(value: Decimal | str | int | float) -> Decimal:
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class PricedLine:
    product_id: str
    name: str
    category: str
    quantity: int
    unit_price: Decimal

    @property
    def line_total(self) -> Decimal:
        return money(self.unit_price * self.quantity)


@dataclass(frozen=True)
class PricedOrder:
    lines: tuple[PricedLine, ...]
    subtotal: Decimal
    tax: Decimal
    shipping: Decimal

    @property
    def total(self) -> Decimal:
        return self.subtotal + self.tax + self.shipping


class PricingError(ValueError):
    pass


def price_order(cfg: AdvertiserConfig, items: list[tuple[str, int]]) -> PricedOrder:
    if not items:
        raise PricingError("order must contain at least one item")
    merged: dict[str, int] = {}
    for product_id, qty in items:
        if qty < 1 or qty > 20:
            raise PricingError(f"quantity for {product_id} must be between 1 and 20")
        merged[product_id] = merged.get(product_id, 0) + qty
    lines = []
    for product_id, qty in merged.items():
        product = cfg.product(product_id)
        if product is None:
            raise PricingError(f"unknown product_id for {cfg.advertiser_id}: {product_id}")
        lines.append(PricedLine(product.product_id, product.name, product.category, qty, product.price))
    subtotal = money(sum((line.line_total for line in lines), Decimal(0)))
    tax = money(subtotal * cfg.pricing.tax_rate)
    free_over = cfg.pricing.free_shipping_over
    shipping = Decimal("0.00") if free_over is not None and subtotal >= free_over else money(cfg.pricing.shipping_flat)
    return PricedOrder(tuple(lines), subtotal, tax, shipping)


def expected_value(cfg: AdvertiserConfig, subtotal: Decimal, tax: Decimal, shipping: Decimal) -> Decimal:
    """The GA4 purchase `value` the measurement plan expects, per advertiser definition."""
    if cfg.measurement.value_definition == "order_total":
        return money(subtotal + tax + shipping)
    return money(subtotal)
