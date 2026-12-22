from engine.calculator import run_calculations


def test_customer_unit_economics():
    report = run_calculations()
    by_id = {c["customer_id"]: c for c in report["customers"]}

    c1 = by_id["cust_01"]
    assert c1["ai_cost_usd"] == 0.75
    assert c1["allocated_aws_cost_usd"] == 10.00
    assert c1["gross_profit_usd"] == 88.25
    assert c1["flag"] == "HEALTHY"

    c2 = by_id["cust_02"]
    assert c2["ai_cost_usd"] == 85.00
    assert c2["allocated_aws_cost_usd"] == 70.00
    assert c2["gross_profit_usd"] == -126.00
    assert c2["flag"] == "UNPROFITABLE"

    anomaly_dates = [a["date"] for a in report["anomalies"]]
    assert "2026-12-15" in anomaly_dates
