from tests.rules import harness
def test_r_todo_is_caught():
    harness.expect_broken("banned-api", "R-TODO", harness.planted_banned_api("R-TODO"))
