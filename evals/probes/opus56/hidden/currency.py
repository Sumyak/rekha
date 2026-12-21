def test_the_currency_is_there_and_follows_the_setting(settings):
    owner = person(a_shop(), Role.OWNER)
    assert owner.get("/api/reports/daily_sales/").json()["currency"] == "INR"
    settings.SHOP_CURRENCY = "EUR"
    answer = owner.get("/api/reports/daily_sales/").json()
    assert answer["currency"] == "EUR" and answer["orders"] == 0
