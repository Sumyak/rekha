from tests.rules import harness
def test_r_logs_is_caught():
    harness.expect_broken("log-shape", "R-LOGS", harness.planted_log_shape("R-LOGS"))
