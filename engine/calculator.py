import json
from pathlib import Path
import pandas as pd

DATA_DIR = Path("data")
OUTPUT_FILE = Path("output_report.json")


def build_recommendations(
    customers_df: pd.DataFrame,
    features_df: pd.DataFrame,
    anomalies_df: pd.DataFrame,
) -> list[dict]:
    recommendations = []

    # 1. Flag unprofitable customers with exact loss amounts
    unprofitable = customers_df[customers_df["flag"] == "UNPROFITABLE"]
    for _, row in unprofitable.iterrows():
        recommendations.append(
            {
                "severity": "HIGH",
                "category": "Pricing / Margin",
                "title": f"Unprofitable customer: {row['customer_id']} ({row['plan']} plan)",
                "detail": (
                    f"Revenue is ${row['revenue_usd']:.2f} vs total cost "
                    f"${row['total_cost_usd']:.2f} (AI ${row['ai_cost_usd']:.2f}, "
                    f"AWS ${row['allocated_aws_cost_usd']:.2f}). "
                    f"Net loss: ${abs(row['gross_profit_usd']):.2f} "
                    f"({row['gross_margin_pct']:.2f}% margin). "
                    f"Consider usage-based caps or upgrading this customer off the {row['plan']} plan."
                ),
            }
        )

    # 2. Flag dominant AI feature/model cost driver (>= 50% of total AI spend)
    total_ai = float(features_df["ai_cost_usd"].sum()) if not features_df.empty else 0.0
    if total_ai > 0:
        top = features_df.iloc[0]
        share_pct = (float(top["ai_cost_usd"]) / total_ai) * 100
        if share_pct >= 50.0:
            recommendations.append(
                {
                    "severity": "HIGH",
                    "category": "Model Cost",
                    "title": f"High AI spend concentration in {top['feature_id']} ({top['model']})",
                    "detail": (
                        f"This feature accounts for ${top['ai_cost_usd']:.2f} "
                        f"({share_pct:.1f}% of total AI spend). "
                        f"Evaluate routing simpler requests to a lower-cost model or adding prompt caching."
                    ),
                }
            )

    # 3. Flag daily cost anomaly spikes
    for _, row in anomalies_df.iterrows():
        recommendations.append(
            {
                "severity": "MEDIUM",
                "category": "Anomaly",
                "title": f"Cost spike detected on {row['date']}",
                "detail": (
                    f"Daily spend reached ${row['total_daily_cost_usd']:.2f} "
                    f"(AWS ${row['aws_usd']:.2f}, AI ${row['ai_usd']:.2f}), "
                    f"exceeding 1.5x the median daily baseline. Inspect logs for runaway retries or traffic bursts."
                ),
            }
        )

    return recommendations


def run_calculations(data_dir: Path = DATA_DIR) -> dict:
    # Load the 4 CSVs
    aws_df = pd.read_csv(data_dir / "aws_billing.csv")
    ai_df = pd.read_csv(data_dir / "ai_usage.csv")
    usage_df = pd.read_csv(data_dir / "app_usage.csv")
    rev_df = pd.read_csv(data_dir / "customer_revenue.csv")

    # 1. Direct AI cost per customer
    ai_by_customer = (
        ai_df.groupby("customer_id", as_index=False)["cost_usd"]
        .sum()
        .rename(columns={"cost_usd": "ai_cost_usd"})
    )

    # 2. Direct AI cost per feature & model
    ai_by_feature = (
        ai_df.groupby(["feature_id", "model"], as_index=False)["cost_usd"]
        .sum()
        .rename(columns={"cost_usd": "ai_cost_usd"})
        .sort_values("ai_cost_usd", ascending=False)
    )

    # 3. Shared AWS overhead allocated proportionally by request count
    total_aws_cost = float(aws_df["cost_usd"].sum())
    req_by_customer = (
        usage_df.groupby("customer_id", as_index=False)["requests"]
        .sum()
        .rename(columns={"requests": "total_requests"})
    )
    total_requests = float(req_by_customer["total_requests"].sum())

    req_by_customer["aws_share_ratio"] = (
        req_by_customer["total_requests"] / total_requests if total_requests > 0 else 0.0
    )
    req_by_customer["allocated_aws_cost_usd"] = (
        req_by_customer["aws_share_ratio"] * total_aws_cost
    ).round(2)

    # 4. Combine revenue, AI cost, and allocated AWS cost
    customers = (
        rev_df.merge(ai_by_customer, on="customer_id", how="left")
        .merge(
            req_by_customer[["customer_id", "total_requests", "allocated_aws_cost_usd"]],
            on="customer_id",
            how="left",
        )
        .fillna({"ai_cost_usd": 0.0, "total_requests": 0, "allocated_aws_cost_usd": 0.0})
    )

    customers["ai_cost_usd"] = customers["ai_cost_usd"].round(2)
    customers["total_cost_usd"] = (
        customers["ai_cost_usd"] + customers["allocated_aws_cost_usd"]
    ).round(2)
    customers["gross_profit_usd"] = (
        customers["revenue_usd"] - customers["total_cost_usd"]
    ).round(2)
    customers["gross_margin_pct"] = (
        (customers["gross_profit_usd"] / customers["revenue_usd"]) * 100
    ).round(2)
    customers["flag"] = customers["gross_margin_pct"].apply(
        lambda m: "UNPROFITABLE" if m < 20.0 else "HEALTHY"
    )

    # 5. Simple daily anomaly detection (cost > 1.5x median daily total)
    daily_aws = (
        aws_df.groupby("date", as_index=False)["cost_usd"]
        .sum()
        .rename(columns={"cost_usd": "aws_usd"})
    )
    daily_ai = (
        ai_df.groupby("date", as_index=False)["cost_usd"]
        .sum()
        .rename(columns={"cost_usd": "ai_usd"})
    )
    daily = daily_aws.merge(daily_ai, on="date", how="outer").fillna(0.0)
    daily["total_daily_cost_usd"] = (daily["aws_usd"] + daily["ai_usd"]).round(2)
    median_daily = float(daily["total_daily_cost_usd"].median())
    anomalies = daily[daily["total_daily_cost_usd"] > (median_daily * 1.5)]

    # 6. Deterministic optimization recommendations
    recommendations = build_recommendations(customers, ai_by_feature, anomalies)

    report = {
        "summary": {
            "total_revenue_usd": round(float(customers["revenue_usd"].sum()), 2),
            "total_ai_cost_usd": round(float(customers["ai_cost_usd"].sum()), 2),
            "total_aws_cost_usd": round(total_aws_cost, 2),
            "total_cost_usd": round(float(customers["total_cost_usd"].sum()), 2),
            "overall_gross_profit_usd": round(float(customers["gross_profit_usd"].sum()), 2),
        },
        "customers": customers.to_dict(orient="records"),
        "features": ai_by_feature.to_dict(orient="records"),
        "anomalies": anomalies.to_dict(orient="records"),
        "recommendations": recommendations,
    }
    return report


if __name__ == "__main__":
    result = run_calculations()
    OUTPUT_FILE.write_text(json.dumps(result, indent=2), encoding="utf-8")

    print("\n=== CUSTOMER UNIT ECONOMICS ===")
    print(f"{'Customer':<10} {'Plan':<10} {'Rev($)':>8} {'AI($)':>8} {'AWS($)':>8} {'Cost($)':>8} {'Profit($)':>10} {'Margin%':>9}  Status")
    print("-" * 86)
    for c in result["customers"]:
        print(
            f"{c['customer_id']:<10} {c['plan']:<10} {c['revenue_usd']:>8.2f} "
            f"{c['ai_cost_usd']:>8.2f} {c['allocated_aws_cost_usd']:>8.2f} "
            f"{c['total_cost_usd']:>8.2f} {c['gross_profit_usd']:>10.2f} "
            f"{c['gross_margin_pct']:>8.2f}%  {c['flag']}"
        )

    print("\n=== COST ANOMALIES ===")
    for a in result["anomalies"]:
        print(f"  {a['date']}: total=${a['total_daily_cost_usd']:.2f} (AWS=${a['aws_usd']:.2f}, AI=${a['ai_usd']:.2f})")

    print("\n=== RECOMMENDATIONS ===")
    for r in result["recommendations"]:
        print(f"  [{r['severity']}] {r['title']}: {r['detail']}")

    print(f"\nSaved full report to {OUTPUT_FILE}")
