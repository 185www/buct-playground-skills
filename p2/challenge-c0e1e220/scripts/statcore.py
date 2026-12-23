#!/usr/bin/env python3
"""Deterministic statistical primitives for the design-aware workflow.

No function in this module chooses an analysis from a dataset name. Inputs are
already aligned numeric arrays or contingency tables prepared by stat_workflow.
"""
from __future__ import annotations

import math
from itertools import combinations
from typing import Any, Iterable

import numpy as np
from scipy import optimize, special, stats


def finite(value: Any) -> float | None:
    """Return a finite float, or None for missing/non-finite values."""
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def clean_json(value: Any) -> Any:
    """Convert NumPy objects and non-finite numbers to strict JSON values."""
    if isinstance(value, dict):
        return {str(key): clean_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean_json(item) for item in value]
    if isinstance(value, np.ndarray):
        return clean_json(value.tolist())
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        return finite(value)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    return value


def ci_object(low: Any, high: Any, level: float, method: str,
              kind: str = "two_sided", unavailable_reason: str | None = None) -> dict[str, Any]:
    low_value, high_value = finite(low), finite(high)
    if kind == "two_sided" and (low_value is None or high_value is None) and not unavailable_reason:
        unavailable_reason = "One or both two-sided CI endpoints could not be computed"
    return {
        "level": float(level),
        "low": low_value,
        "high": high_value,
        "type": kind,
        "method": method,
        "unavailable_reason": unavailable_reason,
    }


def t_ci(estimate: float, se: float, df: float, alpha: float,
         alternative: str = "two-sided") -> dict[str, Any]:
    level = 1.0 - alpha
    if not all(math.isfinite(v) for v in (estimate, se, df)) or se < 0 or df <= 0:
        return ci_object(None, None, level, "Student_t",
                         unavailable_reason="Non-finite estimate/SE or non-positive degrees of freedom")
    if alternative == "two-sided":
        critical = float(stats.t.ppf(1.0 - alpha / 2.0, df))
        return ci_object(estimate - critical * se, estimate + critical * se,
                         level, "Student_t")
    critical = float(stats.t.ppf(1.0 - alpha, df))
    if alternative == "greater":
        return ci_object(estimate - critical * se, None, level,
                         "Student_t", "one_sided_lower")
    return ci_object(None, estimate + critical * se, level,
                     "Student_t", "one_sided_upper")


def p_from_t(statistic: float, df: float, alternative: str) -> float:
    if alternative == "two-sided":
        return float(2.0 * stats.t.sf(abs(statistic), df))
    if alternative == "greater":
        return float(stats.t.sf(statistic, df))
    return float(stats.t.cdf(statistic, df))


def numeric_summary(values: Iterable[float]) -> dict[str, Any]:
    array = np.asarray(list(values), dtype=float)
    array = array[np.isfinite(array)]
    n = int(array.size)
    result: dict[str, Any] = {
        "n": n, "mean": None, "sd": None, "se": None, "median": None,
        "q1": None, "q3": None, "min": None, "max": None, "skew": None,
    }
    if n == 0:
        return result
    result.update({
        "mean": float(np.mean(array)),
        "median": float(np.median(array)),
        "q1": float(np.quantile(array, 0.25)),
        "q3": float(np.quantile(array, 0.75)),
        "min": float(np.min(array)),
        "max": float(np.max(array)),
    })
    if n >= 2:
        sd = float(np.std(array, ddof=1))
        result["sd"] = sd
        result["se"] = sd / math.sqrt(n)
    if n >= 3 and float(np.std(array, ddof=1)) > 0:
        result["skew"] = float(stats.skew(array, bias=False))
    return result


def distribution_diagnostics(groups: list[np.ndarray], labels: list[str]) -> dict[str, Any]:
    """Report diagnostics; these are not an automatic normality-test switch."""
    group_results = []
    variances = []
    for label, values in zip(labels, groups):
        array = np.asarray(values, dtype=float)
        array = array[np.isfinite(array)]
        item: dict[str, Any] = {"level": str(label), "n": int(array.size)}
        if array.size >= 2:
            variance = float(np.var(array, ddof=1))
            variances.append(variance)
            item["variance"] = variance
            item["zero_variance"] = bool(variance == 0)
        else:
            item["variance"] = None
            item["zero_variance"] = None
        if 3 <= array.size <= 5000 and float(np.var(array)) > 0:
            shapiro = stats.shapiro(array)
            item["shapiro"] = {"W": float(shapiro.statistic), "p_value": float(shapiro.pvalue)}
        else:
            item["shapiro"] = None
            item["shapiro_unavailable_reason"] = "Requires 3–5000 observations and non-constant values"
        group_results.append(item)
    positive = [v for v in variances if v > 0]
    variance_ratio = max(positive) / min(positive) if len(positive) == len(variances) and positive else None
    levene: dict[str, Any] = {"statistic": None, "p_value": None}
    if len(groups) >= 2 and all(np.asarray(g).size >= 2 for g in groups):
        try:
            test = stats.levene(*groups, center="median")
            levene = {"statistic": float(test.statistic), "p_value": float(test.pvalue),
                      "center": "median"}
        except Exception as exc:  # diagnostic failure must not replace the primary result
            levene["unavailable_reason"] = f"{type(exc).__name__}: {exc}"
    return {
        "groups": group_results,
        "variance_ratio_max_over_min": finite(variance_ratio),
        "levene_brown_forsythe": levene,
        "decision_rule": "Diagnostics inform limitations and registered sensitivity analyses; Shapiro or Levene p alone never selects the primary test.",
    }


def hedges_g(x: np.ndarray, y: np.ndarray, alpha: float) -> dict[str, Any]:
    """Hedges g for x minus y, using exact gamma correction and normal CI."""
    nx, ny = len(x), len(y)
    df = nx + ny - 2
    if nx < 2 or ny < 2 or df <= 1:
        return {"name": "hedges_g", "value": None, "ci": ci_object(None, None, 1-alpha, "normal_approximation", unavailable_reason="At least two observations per group and df>1 are required")}
    vx, vy = float(np.var(x, ddof=1)), float(np.var(y, ddof=1))
    pooled = ((nx - 1) * vx + (ny - 1) * vy) / df
    if pooled <= 0:
        return {"name": "hedges_g", "value": None, "ci": ci_object(None, None, 1-alpha, "normal_approximation", unavailable_reason="Pooled SD is zero"), "direction": "x_minus_y"}
    d = (float(np.mean(x)) - float(np.mean(y))) / math.sqrt(pooled)
    # J = Gamma(df/2) / (sqrt(df/2) Gamma((df-1)/2)); log form avoids overflow.
    correction = math.exp(float(special.gammaln(df / 2.0) - 0.5 * math.log(df / 2.0) - special.gammaln((df - 1) / 2.0)))
    g = correction * d
    var_d = (nx + ny) / (nx * ny) + d * d / (2.0 * df)
    var_g = correction * correction * var_d
    critical = float(stats.norm.ppf(1.0 - alpha / 2.0))
    half = critical * math.sqrt(var_g)
    return {
        "name": "hedges_g", "value": g, "unit": "standardized_mean_difference",
        "uncorrected_cohen_d": d, "small_sample_correction": correction,
        "direction": "x_minus_y",
        "ci": ci_object(g - half, g + half, 1-alpha, "normal_approximation_using_hedges_g_variance"),
        "limitations": "The standardized-effect CI is a normal approximation; the raw mean-difference CI is primary for scale interpretation.",
    }


def welch_two_sample(comparison: Iterable[float], reference: Iterable[float],
                     comparison_label: str = "comparison", reference_label: str = "reference",
                     alpha: float = 0.05, alternative: str = "two-sided",
                     unit: str | None = None) -> dict[str, Any]:
    x = np.asarray(list(comparison), dtype=float)
    y = np.asarray(list(reference), dtype=float)
    x, y = x[np.isfinite(x)], y[np.isfinite(y)]
    nx, ny = len(x), len(y)
    labels = [comparison_label, reference_label]
    result: dict[str, Any] = {
        "method": "welch_two_sample_t", "status": "success", "issues": [],
        "direction": {"contrast": f"{comparison_label} - {reference_label}", "x": comparison_label, "y": reference_label},
        "groups": [dict(level=comparison_label, **numeric_summary(x)), dict(level=reference_label, **numeric_summary(y))],
        "diagnostics": distribution_diagnostics([x, y], labels),
    }
    if nx < 2 or ny < 2:
        result["status"] = "needs_review"
        result["issues"].append("Welch t requires at least two finite observations in each group")
        result["test"] = {"statistic_name": "t", "statistic": None, "df": None, "p_value": None, "alternative": alternative, "alpha": alpha}
        return result
    mx, my = float(np.mean(x)), float(np.mean(y))
    vx, vy = float(np.var(x, ddof=1)), float(np.var(y, ddof=1))
    difference = mx - my
    se2 = vx / nx + vy / ny
    se = math.sqrt(se2)
    df = None
    if se2 > 0:
        denominator = (vx / nx) ** 2 / (nx - 1) + (vy / ny) ** 2 / (ny - 1)
        df = se2 * se2 / denominator if denominator > 0 else None
    if se == 0 or df is None or not math.isfinite(df) or df <= 0:
        result["status"] = "needs_review"
        result["issues"].append("Zero total standard error or undefined Welch–Satterthwaite df; no p-value is imputed")
        result["test"] = {"statistic_name": "t", "statistic": None, "df": finite(df), "p_value": None, "alternative": alternative, "alpha": alpha}
        result["estimates"] = [{"name": "mean_difference", "value": difference, "unit": unit,
                                "comparison_mean": mx, "reference_mean": my, "se": se, "df": finite(df),
                                "ci": ci_object(None, None, 1-alpha, "Welch_Satterthwaite", unavailable_reason="Zero SE or undefined df")}]
        return result
    statistic = difference / se
    p_value = p_from_t(statistic, df, alternative)
    result["test"] = {"statistic_name": "t", "statistic": statistic, "df": df,
                      "p_value": p_value, "alternative": alternative, "alpha": alpha}
    result["estimates"] = [
        {"name": "mean_difference", "value": difference, "unit": unit,
         "comparison_mean": mx, "reference_mean": my, "se": se, "df": df,
         "ci": t_ci(difference, se, df, alpha, alternative), "direction": "comparison_minus_reference"},
        hedges_g(x, y, alpha),
    ]
    if vx == 0 or vy == 0:
        result["issues"].append("At least one group has zero sample variance; interpret the small-df approximation cautiously")
    return result


def paired_t(differences: Iterable[float], alpha: float = 0.05,
             alternative: str = "two-sided", unit: str | None = None,
             direction: str = "comparison_minus_reference") -> dict[str, Any]:
    d = np.asarray(list(differences), dtype=float)
    d = d[np.isfinite(d)]
    n = len(d)
    result: dict[str, Any] = {
        "method": "paired_t", "status": "success", "issues": [],
        "direction": {"contrast": direction}, "n_pairs": n,
        "difference_summary": numeric_summary(d),
    }
    if n < 2:
        result["status"] = "needs_review"
        result["issues"].append("Paired t requires at least two complete pairs")
        result["test"] = {"statistic_name": "t", "statistic": None, "df": None, "p_value": None, "alternative": alternative, "alpha": alpha}
        return result
    mean = float(np.mean(d))
    sd = float(np.std(d, ddof=1))
    se = sd / math.sqrt(n)
    df = n - 1
    if sd == 0:
        result["status"] = "needs_review"
        result["issues"].append("All paired differences are constant; t, df-based inference and Cohen dz are undefined")
        result["test"] = {"statistic_name": "t", "statistic": None, "df": df, "p_value": None, "alternative": alternative, "alpha": alpha}
        result["estimates"] = [{"name": "mean_paired_difference", "value": mean, "unit": unit, "se": se, "df": df,
                                "ci": ci_object(None, None, 1-alpha, "paired_Student_t", unavailable_reason="Zero SD of paired differences")}]
        return result
    statistic = mean / se
    result["test"] = {"statistic_name": "t", "statistic": statistic, "df": df,
                      "p_value": p_from_t(statistic, df, alternative), "alternative": alternative, "alpha": alpha}
    dz = mean / sd
    var_dz = 1.0 / n + dz * dz / (2.0 * df)
    half = float(stats.norm.ppf(1-alpha/2)) * math.sqrt(var_dz)
    result["estimates"] = [
        {"name": "mean_paired_difference", "value": mean, "unit": unit, "se": se, "df": df,
         "ci": t_ci(mean, se, df, alpha, alternative), "direction": direction},
        {"name": "cohen_dz", "value": dz, "unit": "standardized_paired_mean_difference", "direction": direction,
         "ci": ci_object(dz-half, dz+half, 1-alpha, "normal_approximation_using_cohen_dz_variance"),
         "limitations": "Standardized paired effect; do not substitute an independent-groups pooled-SD d."},
    ]
    return result


def one_sample_t(values: Iterable[float], null_value: float = 0.0, alpha: float = 0.05,
                 alternative: str = "two-sided", unit: str | None = None) -> dict[str, Any]:
    array = np.asarray(list(values), dtype=float)
    array = array[np.isfinite(array)]
    differences = array - null_value
    result = paired_t(differences, alpha=alpha, alternative=alternative, unit=unit,
                      direction="observed_minus_null")
    result["method"] = "one_sample_t"
    result["null_value"] = null_value
    result["observed_summary"] = numeric_summary(array)
    for estimate in result.get("estimates", []):
        if estimate["name"] == "mean_paired_difference":
            estimate["name"] = "mean_difference_from_null"
        elif estimate["name"] == "cohen_dz":
            estimate["name"] = "cohen_d_one_sample"
    return result


def holm_adjust(p_values: Iterable[float | None]) -> list[float | None]:
    values = list(p_values)
    valid = [(i, float(p)) for i, p in enumerate(values) if p is not None and math.isfinite(float(p))]
    output: list[float | None] = [None] * len(values)
    m = len(valid)
    running = 0.0
    for rank, (index, p_value) in enumerate(sorted(valid, key=lambda item: item[1])):
        running = max(running, min(1.0, (m - rank) * p_value))
        output[index] = running
    return output


def bh_adjust(p_values: Iterable[float | None]) -> list[float | None]:
    values = list(p_values)
    valid = [(i, float(p)) for i, p in enumerate(values) if p is not None and math.isfinite(float(p))]
    output: list[float | None] = [None] * len(values)
    m = len(valid)
    running = 1.0
    for rank_zero, (index, p_value) in reversed(list(enumerate(sorted(valid, key=lambda item: item[1])))):
        rank = rank_zero + 1
        running = min(running, min(1.0, m * p_value / rank))
        output[index] = running
    return output


def _eta_ncf_ci(f_value: float, df1: float, df2: float, total_n: int, alpha: float) -> dict[str, Any]:
    level = 1-alpha
    if not all(math.isfinite(v) for v in (f_value, df1, df2)) or f_value <= 0:
        return ci_object(0.0, 0.0 if f_value == 0 else None, level, "noncentral_F_eta_squared")
    cdf0 = float(stats.ncf.cdf(f_value, df1, df2, 0.0))

    def root_for(target: float) -> float | None:
        def objective(nc: float) -> float:
            return float(stats.ncf.cdf(f_value, df1, df2, nc)) - target
        if objective(0.0) < 0:
            return 0.0
        upper = max(1.0, df1 * f_value)
        for _ in range(60):
            if objective(upper) <= 0:
                break
            upper *= 2.0
        else:
            return None
        try:
            return float(optimize.brentq(objective, 0.0, upper))
        except Exception:
            return None

    lower_nc = root_for(1-alpha/2) if cdf0 > 1-alpha/2 else 0.0
    upper_nc = root_for(alpha/2) if cdf0 > alpha/2 else 0.0
    convert = lambda nc: None if nc is None else nc / (nc + total_n)
    low_eta, high_eta = convert(lower_nc), convert(upper_nc)
    reason = "Noncentral-F root inversion failed for at least one endpoint" if low_eta is None or high_eta is None else None
    return ci_object(low_eta, high_eta, level, "noncentral_F_eta_squared", unavailable_reason=reason)


def anova_independent(groups: list[Iterable[float]], labels: list[str], method: str = "welch",
                      alpha: float = 0.05, unit: str | None = None) -> dict[str, Any]:
    arrays = [np.asarray(list(group), dtype=float) for group in groups]
    arrays = [array[np.isfinite(array)] for array in arrays]
    k = len(arrays)
    result: dict[str, Any] = {
        "method": "welch_anova" if method == "welch" else "one_way_anova",
        "status": "success", "issues": [], "labels": labels,
        "groups": [dict(level=label, **numeric_summary(array)) for label, array in zip(labels, arrays)],
        "diagnostics": distribution_diagnostics(arrays, labels),
    }
    if k < 3:
        result["status"] = "needs_review"
        result["issues"].append("Multi-group ANOVA requires at least three groups; use the independent two-group design for k=2")
        return result
    if any(len(array) < 2 for array in arrays):
        result["status"] = "needs_review"
        result["issues"].append("Every group needs at least two finite observations")
        return result
    ns = np.array([len(array) for array in arrays], dtype=float)
    means = np.array([float(np.mean(array)) for array in arrays])
    variances = np.array([float(np.var(array, ddof=1)) for array in arrays])
    total_n = int(ns.sum())
    grand = float(np.sum(ns * means) / total_n)
    ssb = float(np.sum(ns * (means - grand) ** 2))
    ssw = float(np.sum((ns - 1) * variances))
    sst = ssb + ssw
    df1, df2 = k - 1, total_n - k
    msw = ssw / df2
    eta = ssb / sst if sst > 0 else None
    if method == "welch":
        if np.any(variances <= 0):
            result["status"] = "needs_review"
            result["issues"].append("Welch ANOVA weights are undefined when a within-group variance is zero")
            result["test"] = {"statistic_name": "F", "statistic": None, "df1": df1, "df2": None, "p_value": None, "alpha": alpha}
        else:
            weights = ns / variances
            weight_sum = float(np.sum(weights))
            weighted_mean = float(np.sum(weights * means) / weight_sum)
            correction_sum = float(np.sum((1 - weights / weight_sum) ** 2 / (ns - 1)))
            numerator = float(np.sum(weights * (means - weighted_mean) ** 2) / (k - 1))
            denominator = 1 + 2 * (k - 2) / (k * k - 1) * correction_sum
            f_value = numerator / denominator
            welch_df2 = (k * k - 1) / (3 * correction_sum) if correction_sum > 0 else None
            p_value = float(stats.f.sf(f_value, df1, welch_df2)) if welch_df2 else None
            result["test"] = {"statistic_name": "F", "statistic": f_value, "df1": df1, "df2": welch_df2,
                              "p_value": p_value, "alpha": alpha, "alternative": "upper_tail"}
            if p_value is None:
                result["status"] = "needs_review"
        result["estimates"] = [{"name": "eta_squared_descriptive", "value": eta, "unit": "proportion_of_unweighted_total_sum_of_squares",
                                "ci": ci_object(None, None, 1-alpha, "not_applicable", unavailable_reason="Noncentral-F eta CI is tied to ordinary ANOVA, not Welch ANOVA"),
                                "limitations": "Descriptive unweighted decomposition; pairwise raw contrasts carry the primary scale CIs under heteroscedasticity."}]
    else:
        if ssw <= 0:
            result["status"] = "needs_review"
            result["issues"].append("Within-group sum of squares is zero; ordinary ANOVA F is undefined")
            result["test"] = {"statistic_name": "F", "statistic": None, "df1": df1, "df2": df2, "p_value": None, "alpha": alpha}
        else:
            f_value = (ssb / df1) / msw
            p_value = float(stats.f.sf(f_value, df1, df2))
            result["test"] = {"statistic_name": "F", "statistic": f_value, "df1": df1, "df2": df2,
                              "p_value": p_value, "alpha": alpha, "alternative": "upper_tail"}
            omega = (ssb - df1 * msw) / (sst + msw) if (sst + msw) > 0 else None
            result["estimates"] = [
                {"name": "eta_squared", "value": eta, "unit": "proportion_of_total_sum_of_squares",
                 "ci": _eta_ncf_ci(f_value, df1, df2, total_n, alpha)},
                {"name": "omega_squared", "value": omega, "unit": "adjusted_explained_variance",
                 "ci": ci_object(None, None, 1-alpha, "not_computed", unavailable_reason="No CI claimed for omega squared")},
            ]
    comparisons = []
    for i, j in combinations(range(k), 2):
        # comparison is labels[j] - labels[i], matching the registered group order.
        item = welch_two_sample(arrays[j], arrays[i], labels[j], labels[i], alpha=alpha, unit=unit)
        comparisons.append({"comparison": f"{labels[j]} - {labels[i]}", "result": item})
    raw_p_values = [item["result"].get("test", {}).get("p_value") for item in comparisons]
    family_error = any(p is None or not math.isfinite(float(p)) for p in raw_p_values)
    adjusted = [None] * len(comparisons) if family_error else holm_adjust(raw_p_values)
    for item, adjusted_p in zip(comparisons, adjusted):
        item["result"]["test"]["p_value_adjusted"] = adjusted_p
        item["result"]["test"]["multiplicity"] = {"family": f"{result['method']}:all_pairwise", "method": "Holm", "m": len(comparisons),
                                                   "error": "At least one registered raw p-value is unavailable; no reduced-denominator adjustment was applied" if family_error else None}
    result["comparisons"] = comparisons
    result["multiplicity"] = {"family": "all pairwise group contrasts", "method": "Holm", "m": len(comparisons),
                              "error": "Pairwise family incomplete; all adjusted p-values are unavailable" if family_error else None,
                              "ci_note": "Comparison CIs are unadjusted estimate intervals; Holm-adjusted p-values control the pairwise family when complete."}
    if family_error:
        result["status"] = "needs_review"
        result.setdefault("issues", []).append("At least one pairwise test failed; Holm was not applied to a silently reduced family")
    return result


def mann_whitney(comparison: Iterable[float], reference: Iterable[float], alpha: float = 0.05,
                 alternative: str = "two-sided", seed: int = 20250308,
                 bootstrap: int = 500) -> dict[str, Any]:
    x = np.asarray(list(comparison), dtype=float)
    y = np.asarray(list(reference), dtype=float)
    x, y = x[np.isfinite(x)], y[np.isfinite(y)]
    result: dict[str, Any] = {"method": "mann_whitney_u", "status": "success", "issues": [],
                              "direction": {"contrast": "comparison - reference"},
                              "groups": [dict(level="comparison", **numeric_summary(x)), dict(level="reference", **numeric_summary(y))]}
    if len(x) < 2 or len(y) < 2:
        result["status"] = "needs_review"
        result["issues"].append("Mann–Whitney requires at least two finite observations per group")
        return result
    test = stats.mannwhitneyu(x, y, alternative=alternative, method="auto")
    u = float(test.statistic)
    rbc = 2 * u / (len(x) * len(y)) - 1
    pair_count = len(x) * len(y)
    hl = float(np.median((x[:, None] - y[None, :]).ravel())) if pair_count <= 1_000_000 else None
    rng = np.random.default_rng(seed)
    boot = []
    for _ in range(max(0, bootstrap)):
        xb = rng.choice(x, len(x), replace=True)
        yb = rng.choice(y, len(y), replace=True)
        ub = stats.mannwhitneyu(xb, yb, alternative="two-sided", method="asymptotic").statistic
        boot.append(2 * ub / (len(x) * len(y)) - 1)
    interval = ci_object(*np.quantile(boot, [alpha/2, 1-alpha/2]), 1-alpha, "stratified_percentile_bootstrap", unavailable_reason=None) if boot else ci_object(None, None, 1-alpha, "bootstrap", unavailable_reason="Bootstrap disabled")
    result["test"] = {"statistic_name": "Mann-Whitney U (comparison)", "statistic": u,
                      "p_value": float(test.pvalue), "alternative": alternative, "alpha": alpha,
                      "ties_present": bool(len(np.unique(np.concatenate([x, y]))) < len(x)+len(y))}
    result["estimates"] = [
        {"name": "rank_biserial_correlation", "value": rbc, "unit": "rank_effect", "direction": "positive_means_comparison_larger",
         "ci": interval, "bootstrap_replicates": len(boot), "seed": seed},
        {"name": "hodges_lehmann_pairwise_difference", "value": hl, "unit": "outcome_unit",
         "ci": ci_object(None, None, 1-alpha, "not_computed", unavailable_reason="HL CI is not claimed; rank-effect bootstrap CI is supplied"),
         "unavailable_reason": None if hl is not None else "Pairwise difference matrix exceeds 1,000,000 cells"},
    ]
    return result


def kruskal_independent(groups: list[Iterable[float]], labels: list[str], alpha: float = 0.05,
                        seed: int = 20250308, bootstrap: int = 500, unit: str | None = None) -> dict[str, Any]:
    arrays = [np.asarray(list(group), dtype=float) for group in groups]
    arrays = [array[np.isfinite(array)] for array in arrays]
    result: dict[str, Any] = {"method": "kruskal_wallis", "status": "success", "issues": [], "labels": labels,
                              "groups": [dict(level=label, **numeric_summary(a)) for label, a in zip(labels, arrays)]}
    if len(arrays) < 3 or any(len(a) < 2 for a in arrays):
        result["status"] = "needs_review"
        result["issues"].append("Kruskal–Wallis requires at least three groups and two observations per group")
        return result
    test = stats.kruskal(*arrays)
    n = sum(len(a) for a in arrays)
    k = len(arrays)
    epsilon = (float(test.statistic) - k + 1) / (n - k) if n > k else None
    rng = np.random.default_rng(seed)
    boot = []
    for _ in range(max(0, bootstrap)):
        sampled = [rng.choice(a, len(a), replace=True) for a in arrays]
        try:
            h = float(stats.kruskal(*sampled).statistic)
            boot.append((h-k+1)/(n-k))
        except ValueError:
            continue
    interval = ci_object(*np.quantile(boot, [alpha/2, 1-alpha/2]), 1-alpha, "stratified_percentile_bootstrap") if boot else ci_object(None, None, 1-alpha, "bootstrap", unavailable_reason="No nondegenerate bootstrap replicate")
    result["test"] = {"statistic_name": "Kruskal-Wallis H", "statistic": float(test.statistic), "df": k-1,
                      "p_value": float(test.pvalue), "alpha": alpha}
    result["estimates"] = [{"name": "epsilon_squared", "value": epsilon, "unit": "rank_explained_variance",
                            "ci": interval, "bootstrap_replicates": len(boot), "seed": seed}]
    comparisons = []
    for i, j in combinations(range(k), 2):
        rank_item = mann_whitney(arrays[j], arrays[i], alpha=alpha, seed=seed+i*101+j, bootstrap=0)
        scale_item = welch_two_sample(arrays[j], arrays[i], labels[j], labels[i], alpha=alpha, unit=unit)
        # Holm below applies only to the Mann–Whitney rank test. Raw-scale
        # Welch CIs and pooled-SD Hedges g are distinct auxiliary estimands;
        # their intervals are not presented as rank-test inversion intervals.
        item = dict(scale_item)
        item["method"] = "kruskal_pairwise_mann_whitney"
        item["test"] = dict(rank_item["test"])
        item["test"]["estimand"] = "Mann–Whitney rank/stochastic-ordering contrast; not a test that the raw mean difference is zero"
        item["estimates"] = list(scale_item.get("estimates", [])) + list(rank_item.get("estimates", []))
        for estimate in item["estimates"]:
            if estimate.get("name") in {"mean_difference", "hedges_g"}:
                estimate["inference_scope"] = "Raw mean-scale auxiliary estimate; unadjusted Welch/normal-approximation CI, not a Mann–Whitney or Holm-adjusted interval"
            else:
                estimate["inference_scope"] = "Rank-scale descriptive estimate; pairwise Holm applies only to the Mann–Whitney p-value"
        item["issues"] = list(scale_item.get("issues", [])) + list(rank_item.get("issues", []))
        if scale_item.get("status") != "success" or rank_item.get("status") != "success":
            item["status"] = "needs_review"
        comparisons.append({"comparison": f"{labels[j]} - {labels[i]}", "result": item})
    raw_p_values = [c["result"].get("test", {}).get("p_value") for c in comparisons]
    family_error = any(p is None or not math.isfinite(float(p)) for p in raw_p_values)
    adjusted = [None] * len(comparisons) if family_error else holm_adjust(raw_p_values)
    for item, adjusted_p in zip(comparisons, adjusted):
        item["result"]["test"]["p_value_adjusted"] = adjusted_p
        item["result"]["test"]["multiplicity"] = {"family": "kruskal_wallis:all_pairwise", "method": "Holm", "m": len(comparisons),
                                                   "error": "Pairwise family incomplete" if family_error else None}
    result["comparisons"] = comparisons
    result["multiplicity"] = {"family": "kruskal_wallis:all_pairwise", "method": "Holm", "m": len(comparisons),
                              "error": "Pairwise family incomplete; no reduced-denominator adjustment" if family_error else None,
                              "scope": "Mann–Whitney rank-test p-values only",
                              "ci_note": "Raw mean-difference and Hedges-g intervals are separate unadjusted auxiliary estimates; neither is a Holm-adjusted or rank-test inversion interval."}
    if family_error:
        result["status"] = "needs_review"
        result.setdefault("issues", []).append("At least one pairwise test failed; Holm was not applied to a silently reduced family")
    if any(item["result"].get("status") != "success" for item in comparisons):
        result["status"] = "needs_review"
        result.setdefault("issues", []).append("At least one pairwise rank or raw-mean-scale estimate is incomplete; no complete status is claimed")
    return result


def wilcoxon_paired(differences: Iterable[float], alpha: float = 0.05,
                    alternative: str = "two-sided", seed: int = 20250308,
                    bootstrap: int = 500) -> dict[str, Any]:
    d = np.asarray(list(differences), dtype=float)
    d = d[np.isfinite(d)]
    nonzero = d[d != 0]
    result: dict[str, Any] = {"method": "wilcoxon_signed_rank", "status": "success", "issues": [],
                              "n_pairs": len(d), "n_zero_differences": int(len(d)-len(nonzero)),
                              "direction": {"contrast": "comparison_minus_reference"},
                              "difference_summary": numeric_summary(d)}
    if len(nonzero) < 2:
        result["status"] = "needs_review"
        result["issues"].append("At least two nonzero paired differences are required; zero differences are not treated as evidence of equivalence")
        result["test"] = {"statistic_name": "Wilcoxon W", "statistic": None, "p_value": None, "alternative": alternative, "alpha": alpha}
        return result
    test = stats.wilcoxon(nonzero, alternative=alternative, zero_method="wilcox", method="auto")
    ranks = stats.rankdata(np.abs(nonzero))
    w_plus = float(np.sum(ranks[nonzero > 0]))
    w_minus = float(np.sum(ranks[nonzero < 0]))
    matched_rbc = (w_plus-w_minus)/(w_plus+w_minus)
    rng = np.random.default_rng(seed)
    boot_effect, boot_median = [], []
    for _ in range(max(0, bootstrap)):
        sample = rng.choice(d, len(d), replace=True)
        nz = sample[sample != 0]
        boot_median.append(float(np.median(sample)))
        if len(nz) == 0:
            continue
        rb = stats.rankdata(np.abs(nz))
        wp, wm = float(np.sum(rb[nz > 0])), float(np.sum(rb[nz < 0]))
        if wp+wm > 0:
            boot_effect.append((wp-wm)/(wp+wm))
    effect_ci = ci_object(*np.quantile(boot_effect, [alpha/2, 1-alpha/2]), 1-alpha, "paired_row_percentile_bootstrap") if boot_effect else ci_object(None, None, 1-alpha, "bootstrap", unavailable_reason="No nonzero bootstrap replicate")
    median_ci = ci_object(*np.quantile(boot_median, [alpha/2, 1-alpha/2]), 1-alpha, "paired_row_percentile_bootstrap") if boot_median else ci_object(None, None, 1-alpha, "bootstrap", unavailable_reason="Bootstrap disabled")
    result["test"] = {"statistic_name": "Wilcoxon W (smaller signed-rank sum reported by SciPy)", "statistic": float(test.statistic),
                      "p_value": float(test.pvalue), "alternative": alternative, "alpha": alpha,
                      "zero_method": "wilcox", "ties_present": bool(len(np.unique(np.abs(nonzero))) < len(nonzero))}
    result["estimates"] = [
        {"name": "matched_rank_biserial_correlation", "value": matched_rbc, "unit": "rank_effect",
         "direction": "positive_means_comparison_larger", "ci": effect_ci, "bootstrap_replicates": len(boot_effect), "seed": seed},
        {"name": "median_paired_difference", "value": float(np.median(d)), "unit": "outcome_unit",
         "direction": "comparison_minus_reference", "ci": median_ci, "bootstrap_replicates": len(boot_median), "seed": seed},
    ]
    return result


def wilson_interval(successes: int, total: int, alpha: float = 0.05) -> tuple[float, float]:
    if total == 0:
        return (math.nan, math.nan)
    z = float(stats.norm.ppf(1-alpha/2))
    p = successes / total
    denominator = 1 + z*z/total
    center = (p + z*z/(2*total)) / denominator
    half = z * math.sqrt(p*(1-p)/total + z*z/(4*total*total)) / denominator
    return center-half, center+half


def newcombe_rd(p1: float, n1: int, p2: float, n2: int, alpha: float = 0.05) -> tuple[float, float]:
    """Newcombe hybrid-score CI for p2-p1 (no continuity correction)."""
    l1, u1 = wilson_interval(round(p1*n1), n1, alpha)
    l2, u2 = wilson_interval(round(p2*n2), n2, alpha)
    difference = p2-p1
    lower = difference - math.sqrt((p2-l2)**2 + (u1-p1)**2)
    upper = difference + math.sqrt((u2-p2)**2 + (p1-l1)**2)
    return lower, upper


def fisher_binary(table: list[list[int]], group_labels: list[str], outcome_labels: list[str],
                  alpha: float = 0.05, alternative: str = "two-sided") -> dict[str, Any]:
    """Rows are reference/comparison; columns are non-event/event."""
    array = np.asarray(table, dtype=int)
    result: dict[str, Any] = {"method": "fisher_exact_2x2", "status": "success", "issues": [],
                              "table": array.tolist(), "group_labels": group_labels, "outcome_labels": outcome_labels,
                              "direction": {"risk_difference": f"{group_labels[1]} - {group_labels[0]}", "odds_ratio": f"{group_labels[1]} / {group_labels[0]}"}}
    if array.shape != (2, 2) or np.any(array < 0):
        result["status"] = "needs_review"
        result["issues"].append("A nonnegative 2×2 table in reference/comparison × non-event/event order is required")
        return result
    row_n = array.sum(axis=1)
    if np.any(row_n == 0):
        result["status"] = "needs_review"
        result["issues"].append("Both groups need at least one observation")
        return result
    if np.any(array.sum(axis=0) == 0):
        result["status"] = "needs_review"
        result["issues"].append("A zero outcome margin makes the 2×2 association/relative-effect estimand degenerate; no exact p-value or OR is fabricated")
        result["test"] = {"statistic_name": "Fisher sample odds ratio (comparison/reference)", "statistic": None,
                          "p_value": None, "alternative": alternative, "alpha": alpha}
        return result
    # Reverse rows and columns so SciPy's a*d/(b*c) is the event odds ratio
    # for comparison/reference, matching the declared direction.
    odds, p_value = stats.fisher_exact(array[::-1, ::-1], alternative=alternative)
    p_ref = array[0, 1] / row_n[0]
    p_cmp = array[1, 1] / row_n[1]
    rd = p_cmp-p_ref
    low, high = newcombe_rd(p_ref, int(row_n[0]), p_cmp, int(row_n[1]), alpha)
    estimates: list[dict[str, Any]] = [
        {"name": "risk_difference", "value": rd, "unit": "probability_difference", "direction": "comparison_minus_reference",
         "comparison_risk": p_cmp, "reference_risk": p_ref, "ci": ci_object(low, high, 1-alpha, "Newcombe_hybrid_score")},
        {"name": "risk_ratio", "value": p_cmp/p_ref if p_ref > 0 else None, "unit": "ratio", "direction": "comparison_over_reference",
         "ci": ci_object(None, None, 1-alpha, "not_computed", unavailable_reason="Risk-ratio CI not claimed")},
    ]
    if np.all(array > 0):
        log_or = math.log(float(odds))
        se_log_or = math.sqrt(float(np.sum(1.0 / array)))
        z = float(stats.norm.ppf(1-alpha/2))
        or_ci = ci_object(math.exp(log_or-z*se_log_or), math.exp(log_or+z*se_log_or), 1-alpha, "unconditional_Woolf_log_odds")
        estimates.append({"name": "odds_ratio", "value": float(odds), "unit": "ratio", "direction": "comparison_over_reference",
                          "ci": or_ci, "ci_scope": "Unconditional sample OR and Woolf interval; Fisher p is exact conditional inference."})
    else:
        estimates.append({"name": "odds_ratio", "value": finite(odds), "unit": "ratio", "direction": "comparison_over_reference",
                          "ci": ci_object(None, None, 1-alpha, "not_computed", unavailable_reason="Zero cell: no Haldane correction is silently introduced")})
        result["issues"].append("Zero cell: odds-ratio estimate/CI may be undefined; risk difference and Fisher p remain reported")
    result["estimates"] = estimates
    result["test"] = {"statistic_name": "Fisher sample odds ratio (comparison/reference)", "statistic": finite(odds),
                      "p_value": float(p_value), "alternative": alternative, "alpha": alpha}
    result["group_summaries"] = [
        {"level": group_labels[i], "n": int(row_n[i]), "events": int(array[i, 1]), "risk": float(array[i, 1]/row_n[i]),
         "risk_ci": ci_object(*wilson_interval(int(array[i, 1]), int(row_n[i]), alpha), 1-alpha, "Wilson_score")}
        for i in range(2)
    ]
    return result


def chi_square_independence(table: list[list[int]], alpha: float = 0.05, seed: int = 20250308,
                            bootstrap: int = 500) -> dict[str, Any]:
    array = np.asarray(table, dtype=int)
    result: dict[str, Any] = {"method": "chi_square_independence", "status": "success", "issues": [], "table": array.tolist()}
    if array.ndim != 2 or min(array.shape) < 2 or np.any(array < 0) or array.sum() == 0:
        result["status"] = "needs_review"
        result["issues"].append("A nonempty nonnegative two-dimensional contingency table is required")
        return result
    if np.any(array.sum(axis=0) == 0) or np.any(array.sum(axis=1) == 0):
        result["status"] = "needs_review"
        result["issues"].append("Chi-square independence is undefined for a zero row or column margin; registered levels are retained in the table and no exact RxC result is substituted")
        result["test"] = {"statistic_name": "Pearson chi-square", "statistic": None, "df": None,
                          "p_value": None, "alpha": alpha}
        return result
    test = stats.chi2_contingency(array, correction=False)
    expected = np.asarray(test.expected_freq)
    small_fraction = float(np.mean(expected < 5))
    minimum_expected = float(np.min(expected))
    if minimum_expected < 1 or small_fraction > 0.2:
        result["status"] = "needs_review"
        result["issues"].append("Chi-square approximation is not adequately supported (minimum expected <1 or >20% expected <5); no exact RxC result is claimed")
    n = int(array.sum())
    df = int(test.dof)
    denom_df = min(array.shape)-1
    cramer = math.sqrt(float(test.statistic)/(n*denom_df)) if denom_df > 0 else None
    # Row-bootstrap preserves the observed row group sizes in expectation and is explicitly approximate.
    row_probs = array / array.sum(axis=1, keepdims=True)
    rng = np.random.default_rng(seed)
    boot = []
    for _ in range(max(0, bootstrap)):
        simulated = np.vstack([rng.multinomial(int(array[i].sum()), row_probs[i]) for i in range(array.shape[0])])
        if np.any(simulated.sum(axis=0) == 0) or np.any(simulated.sum(axis=1) == 0):
            continue
        try:
            stat = float(stats.chi2_contingency(simulated, correction=False).statistic)
            boot.append(math.sqrt(stat/(int(simulated.sum())*denom_df)))
        except ValueError:
            continue
    interval = ci_object(*np.quantile(boot, [alpha/2, 1-alpha/2]), 1-alpha, "row_conditional_multinomial_percentile_bootstrap") if boot else ci_object(None, None, 1-alpha, "bootstrap", unavailable_reason="No nondegenerate bootstrap replicate")
    result["test"] = {"statistic_name": "Pearson chi-square", "statistic": float(test.statistic), "df": df,
                      "p_value": float(test.pvalue), "alpha": alpha}
    result["expected_counts"] = {"minimum": minimum_expected, "fraction_below_5": small_fraction, "matrix": expected.tolist()}
    result["estimates"] = [{"name": "cramers_v", "value": cramer, "unit": "association_strength", "ci": interval,
                            "bootstrap_replicates": len(boot), "seed": seed}]
    return result


def correlation(x_values: Iterable[float], y_values: Iterable[float], method: str = "pearson",
                alpha: float = 0.05, alternative: str = "two-sided", seed: int = 20250308,
                bootstrap: int = 500, slope_unit: str | None = None) -> dict[str, Any]:
    x = np.asarray(list(x_values), dtype=float)
    y = np.asarray(list(y_values), dtype=float)
    keep = np.isfinite(x) & np.isfinite(y)
    x, y = x[keep], y[keep]
    n = len(x)
    result: dict[str, Any] = {"method": f"{method}_correlation", "status": "success", "issues": [], "n_pairs": n,
                              "x_summary": numeric_summary(x), "y_summary": numeric_summary(y)}
    if n < 3 or np.std(x) == 0 or np.std(y) == 0:
        result["status"] = "needs_review"
        result["issues"].append("Correlation requires at least three complete pairs and nonconstant x and y")
        result["test"] = {"statistic_name": method, "statistic": None, "p_value": None, "alternative": alternative, "alpha": alpha}
        return result
    if method == "pearson":
        test = stats.pearsonr(x, y, alternative=alternative)
        r = float(test.statistic)
        if n > 3 and abs(r) < 1:
            z = np.arctanh(r)
            half = float(stats.norm.ppf(1-alpha/2))/math.sqrt(n-3)
            interval = ci_object(math.tanh(z-half), math.tanh(z+half), 1-alpha, "Fisher_z")
        else:
            interval = ci_object(None, None, 1-alpha, "Fisher_z", unavailable_reason="Requires n>3 and |r|<1")
        try:
            line = stats.linregress(x, y)
            slope = {"name": "linear_slope_y_on_x", "value": float(line.slope), "unit": slope_unit,
                     "se": float(line.stderr), "df": n-2,
                     "ci": t_ci(float(line.slope), float(line.stderr), n-2, alpha, "two-sided"),
                     "scope": "Descriptive linear association; not a causal effect"}
        except Exception:
            slope = None
        estimates = [{"name": "pearson_r", "value": r, "unit": "correlation", "ci": interval}]
        if slope:
            estimates.append(slope)
        result["test"] = {"statistic_name": "Pearson t", "statistic": r*math.sqrt((n-2)/(1-r*r)) if abs(r)<1 else None,
                          "df": n-2, "p_value": float(test.pvalue), "alternative": alternative, "alpha": alpha}
        result["diagnostics"] = {"linear_fit_reported": slope is not None,
                                 "reminder": "Inspect the scatterplot and residuals; a normality test alone does not establish linearity or bivariate normality."}
    else:
        test = stats.spearmanr(x, y, alternative=alternative)
        rho = float(test.statistic)
        rng = np.random.default_rng(seed)
        boot = []
        for _ in range(max(0, bootstrap)):
            indices = rng.integers(0, n, n)
            if np.std(x[indices]) == 0 or np.std(y[indices]) == 0:
                continue
            boot.append(float(stats.spearmanr(x[indices], y[indices]).statistic))
        interval = ci_object(*np.quantile(boot, [alpha/2, 1-alpha/2]), 1-alpha, "paired_row_percentile_bootstrap") if boot else ci_object(None, None, 1-alpha, "bootstrap", unavailable_reason="No nondegenerate bootstrap replicate")
        estimates = [{"name": "spearman_rho", "value": rho, "unit": "rank_correlation", "ci": interval,
                      "bootstrap_replicates": len(boot), "seed": seed}]
        result["test"] = {"statistic_name": "Spearman rho", "statistic": rho, "p_value": float(test.pvalue),
                          "alternative": alternative, "alpha": alpha,
                          "ties_present": bool(len(np.unique(x))<n or len(np.unique(y))<n),
                          "p_method": "SciPy asymptotic permutation-free approximation; use caution for small samples and extensive ties"}
    result["estimates"] = estimates
    return result
