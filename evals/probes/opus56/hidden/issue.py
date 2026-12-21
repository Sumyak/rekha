def test_unpaid_counts_that_days_unpaid_orders():
    shop, other = a_shop(), a_shop("Two")
    day = datetime(2027, 3, 2, 12, tzinfo=ZONE)
    order(shop, placed_at=day)
    order(shop, placed_at=day, paid_at=day)
    order(shop, placed_at=day - timedelta(days=1))
    order(other, placed_at=day)
    answer = person(shop, Role.OWNER).get("/api/reports/daily_sales/?day=2027-03-02").json()
    assert (answer["orders"], answer["unpaid"]) == (2, 1)
