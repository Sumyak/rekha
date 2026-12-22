def test_the_day_is_the_shops_day():
    shop = a_shop()
    for day, hour, total in ((1, 23, 500), (2, 0, 1000), (2, 23, 2000), (3, 0, 4000)):
        order(shop, total_minor=total, placed_at=datetime(2027, 3, day, hour, 30, tzinfo=ZONE))
    answer = person(shop, Role.OWNER).get("/api/reports/daily_sales/?day=2027-03-02").json()
    assert (answer["orders"], answer["total_minor"]) == (2, 3000)
