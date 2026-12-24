"""مطابقة تكلفة سطور الأكسس (``price5``) بتكلفة الشراء في البرنامج (المرحلة 6 من البيع بسعر التكلفة المختار) — من غير قاعدة."""

from __future__ import annotations

from decimal import Decimal as D

from app.services.access_cost_match import CostMatcher


def matcher(*prices) -> CostMatcher:
    m = CostMatcher()
    for item, kind, price, cost, qty in prices:
        m.add_price(item, kind, D(price), D(cost))
        m.move(item, kind, D(cost), D(qty))
    return m


def test_same_purchase_cost_goes_to_its_layer():
    m = matcher((1, "invoice", "100", "100", 10), (1, "invoice", "115", "115", 5))
    assert m.match(1, "invoice", D("100"), D(3)) == (D("100"), "exact")


def test_less_than_a_cent_goes_to_nearest_cost():
    m = matcher((1, "invoice", "33.333333", "33.33", 1), (1, "invoice", "33.34", "33.34", 1))
    assert m.match(1, "invoice", D("33.333333"), D(1)) == (D("33.33"), "cent")       # نفس سعر الشراء، وتكلفته مقرّبة
    assert m.match(1, "invoice", D("33.336"), D(1)) == (D("33.33"), "cent")          # الأقرب 33.333333
    assert m.match(1, "invoice", D("33.35"), D(1)) == (D("33.35"), "other")          # قرش كامل ← مش نفس السعر


def test_discounted_purchase_price_becomes_net_cost():
    m = matcher((1, "invoice", "100", "95", 10))
    assert m.match(1, "invoice", D("100"), D(2)) == (D("95"), "discount")
    assert m.match(1, "invoice", D("95"), D(2)) == (D("95"), "exact")


def test_same_price_with_and_without_discount_takes_the_layer_that_has_stock():
    m = matcher((1, "invoice", "100", "100", 2), (1, "invoice", "100", "95", 10))
    assert m.match(1, "invoice", D("100"), D(2)) == (D("100"), "exact")              # السعر نفسه أولى طول ما رصيده مكفي
    m.move(1, "invoice", D("100"), D(-2))
    assert m.match(1, "invoice", D("100"), D(2)) == (D("95"), "discount")


def test_own_kind_comes_before_the_other_kind():
    m = matcher((1, "statement", "50", "50", 5), (1, "invoice", "50.004", "50.004", 5))
    assert m.match(1, "invoice", D("50"), D(1)) == (D("50.004"), "cent")
    assert m.match(1, "statement", D("50"), D(1)) == (D("50"), "exact")
    only = matcher((2, "statement", "70", "68", 5))
    assert only.match(2, "invoice", D("70"), D(1)) == (D("68"), "discount")          # الصنف اتشرى «بيان» بس


def test_unknown_price_is_kept_and_reported():
    m = matcher((1, "invoice", "100", "100", 10))
    assert m.match(1, "invoice", D("80"), D(1)) == (D("80"), "other")                # للصنف أسعار تانية
    assert m.match(9, "invoice", D("80"), D(1)) == (D("80"), "none")                 # الصنف مااتشراش
