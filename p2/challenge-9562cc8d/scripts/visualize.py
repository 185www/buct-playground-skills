#!/usr/bin/env python3
"""Reproducible scientific visualization from actual CSV/JSON/Excel/SQLite inputs.

Commands:
  inspect --input INPUT --work WORK
  run     --input INPUT --work WORK --output OUTPUT [--spec SPEC]
  verify  --output OUTPUT

The run command writes partial, honest deliverables after every figure.
"""
from __future__ import annotations

import argparse
import importlib.metadata
import json
import math
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import time
import traceback
import textwrap
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.font_manager as font_manager
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
import numpy as np
import pandas as pd
from PIL import Image

from sciviz import (
    INTERNAL_COLUMNS, ROW_ID, SOURCE_ID, DataError, TableData, apply_filters,
    auto_specification, axis_label, check_log_values, column_unit,
    complete_cases, correlation_statistic, dataframe_hash, discover_tables,
    extract_units, group_statistics, infer_clean_frame, json_safe,
    nonfinite_json_paths, output_contract_closed, perform_inference, profile_table,
    project_output_contract, read_json, sha256_file, stable_seed, time_statistics,
    validate_output_contract, write_json,
)

PALETTE = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#F0E442", "#000000"]
MARKERS = ["o", "s", "^", "D", "v", "P", "X", "<"]
LINESTYLES = ["-", "--", ":", "-.", "-", "--", ":", "-."]
plt.rcParams["svg.fonttype"] = "path"
plt.rcParams["pdf.fonttype"] = 42
plt.rcParams["ps.fonttype"] = 42
plt.rcParams["font.family"] = ["DejaVu Sans"]


@dataclass
class BuildResult:
    figure: Any
    plot_data: pd.DataFrame
    mapping: dict[str, Any]
    caption_facts: dict[str, Any]
    expected_series: list[dict[str, Any]] = field(default_factory=list)
    actual_series: list[dict[str, Any]] = field(default_factory=list)
    bar_axes: list[Any] = field(default_factory=list)
    extra_changes: list[dict[str, Any]] = field(default_factory=list)
    uncertainties: list[str] = field(default_factory=list)
    auxiliary_data: dict[str, pd.DataFrame] = field(default_factory=dict)


def package_version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "not installed"


def environment_record() -> dict[str, Any]:
    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "numpy": package_version("numpy"),
        "pandas": package_version("pandas"),
        "matplotlib": package_version("matplotlib"),
        "scipy": package_version("scipy"),
        "pillow": package_version("pillow"),
        "openpyxl": package_version("openpyxl"),
        "xlrd": package_version("xlrd"),
        "backend": matplotlib.get_backend(),
        "network_downloads_used": False,
        "pdffonts": shutil.which("pdffonts"),
        "pdftoppm": shutil.which("pdftoppm"),
    }


def safe_name(text: str) -> str:
    value = re.sub(r"[^A-Za-z0-9_.-]+", "_", text).strip("._")
    return value[:90] or "table"


def load_case_and_task(input_dir: Path) -> tuple[dict[str, Any], str]:
    case_path = input_dir / "case.json"
    task_path = input_dir / "task.md"
    if not case_path.is_file():
        raise DataError(f"Missing required {case_path}")
    if not task_path.is_file():
        raise DataError(f"Missing required {task_path}")
    case = read_json(case_path)
    if not isinstance(case, dict):
        raise DataError("case.json must contain an object.")
    return case, task_path.read_text(encoding="utf-8")


def inspect_inputs(input_dir: Path, work: Path) -> dict[str, Any]:
    case, task_text = load_case_and_task(input_dir)
    tables, sources = discover_tables(input_dir, case)
    cleaned: dict[str, pd.DataFrame] = {}
    conversions: list[dict[str, Any]] = []
    units = extract_units(case)
    profiles: list[dict[str, Any]] = []
    snapshot_dir = work / "source-snapshots"
    cleaned_dir = work / "cleaned"
    for table_id, table in tables.items():
        clean, changes = infer_clean_frame(table)
        cleaned[table_id] = clean
        conversions.extend(changes)
        profiles.append(profile_table(table, clean, units))
        snapshot_path = snapshot_dir / f"{safe_name(table_id)}.csv"
        cleaned_path = cleaned_dir / f"{safe_name(table_id)}.csv"
        snapshot_path.parent.mkdir(parents=True, exist_ok=True)
        cleaned_path.parent.mkdir(parents=True, exist_ok=True)
        table.frame.to_csv(snapshot_path, index=False)
        clean.to_csv(cleaned_path, index=False)
    specification = auto_specification(case, task_text, tables, cleaned, units)
    inspection = {
        "case_id": case.get("case_id", case.get("id")),
        "case_sha256": sha256_file(input_dir / "case.json"),
        "task_sha256": sha256_file(input_dir / "task.md"),
        "output_contract": case.get("output_contract", {}),
        "sources": sources,
        "profiles": profiles,
        "unit_map": units,
        "change_records": conversions,
        "candidate_specification": specification,
        "task_requirements": specification.get("task_requirements", []),
        "unresolved_requirements": specification.get("unresolved", []),
        "empty_sources": [profile["table_id"] for profile in profiles if profile["rows"] == 0],
        "source_load_failures": [source for source in sources if source["status"] == "failed"],
    }
    write_json(work / "inspection.json", inspection)
    write_json(work / "plot-spec.auto.json", specification)
    return {"case": case, "task_text": task_text, "tables": tables, "sources": sources, "cleaned": cleaned, "profiles": profiles, "units": units, "conversions": conversions, "specification": specification, "inspection": inspection}


def contract_render_settings(contract: Any) -> dict[str, Any]:
    settings: dict[str, Any] = {}

    def visit(node: Any, parent: str = "") -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                normalized = key.lower().replace("-", "_")
                if normalized in {"dpi", "resolution_dpi", "minimum_dpi"} and isinstance(value, (int, float)):
                    settings["dpi"] = max(int(settings.get("dpi", 0)), int(value))
                elif normalized in {"formats", "figure_formats", "image_formats", "export_formats"} and isinstance(value, list):
                    formats = [str(item).lower().lstrip(".") for item in value if str(item).lower().lstrip(".") in {"png", "svg", "pdf"}]
                    if formats:
                        settings["formats"] = sorted(set(settings.get("formats", []) + formats), key=["png", "svg", "pdf"].index)
                elif normalized in {"width_in", "figure_width_in"} and isinstance(value, (int, float)):
                    settings["width_in"] = float(value)
                elif normalized in {"width_mm", "column_width_mm"} and isinstance(value, (int, float)):
                    settings["width_in"] = float(value) / 25.4
                elif normalized in {"height_in", "figure_height_in"} and isinstance(value, (int, float)):
                    settings["height_in"] = float(value)
                visit(value, normalized)
        elif isinstance(node, list):
            for value in node:
                visit(value, parent)

    visit(contract)
    return settings


def validate_series_encoding(expected: list[dict[str, Any]], actual: list[dict[str, Any]]) -> list[str]:
    errors: list[str] = []
    if len(expected) != len(actual):
        return [f"Series count differs: expected {len(expected)}, observed {len(actual)}."]
    for index, (want, got) in enumerate(zip(expected, actual)):
        for field_name in ("label", "color", "marker", "linestyle", "observation_count"):
            if field_name in want and want[field_name] is not None and want[field_name] != got.get(field_name):
                errors.append(f"Series {index} {field_name}: expected {want[field_name]!r}, observed {got.get(field_name)!r}.")
    return errors


def validate_bar_baseline(axes: list[Any]) -> list[str]:
    errors: list[str] = []
    for index, axis in enumerate(axes):
        containers = [container for container in axis.containers if isinstance(container, matplotlib.container.BarContainer)]
        for container in containers:
            orientation = getattr(container, "orientation", "vertical")
            lower, upper = axis.get_ylim() if orientation == "vertical" else axis.get_xlim()
            if lower > 0 or upper < 0:
                errors.append(f"Bar axis {index} excludes zero: ({lower}, {upper}).")
            for patch in container.patches:
                origin = patch.get_y() if orientation == "vertical" else patch.get_x()
                if abs(origin) > 1e-12:
                    errors.append(f"Bar axis {index} has a {orientation} bar with non-zero baseline {origin}.")
                    break
    return errors


def _collection_color(collection: Any) -> str | None:
    try:
        colors = collection.get_facecolors()
        if len(colors):
            return matplotlib.colors.to_hex(colors[0], keep_alpha=False)
        return matplotlib.colors.to_hex(collection.get_color(), keep_alpha=False)
    except Exception:
        return None


def register_series(build: BuildResult, label: str, color: str, marker: str, artist: Any, linestyle: str | None = None, observation_count: int | None = None) -> None:
    expected = {"label": label, "color": color.lower(), "marker": marker}
    actual = {"label": label, "color": color.lower(), "marker": marker}
    if linestyle is not None:
        expected["linestyle"] = linestyle
        actual["linestyle"] = linestyle
    if observation_count is not None:
        expected["observation_count"] = int(observation_count)
        actual["observation_count"] = int(observation_count)
    if isinstance(artist, Line2D):
        actual.update({"color": matplotlib.colors.to_hex(artist.get_color()).lower(), "marker": artist.get_marker(), "linestyle": artist.get_linestyle()})
        if observation_count is not None:
            y_data = np.asarray(artist.get_ydata(), dtype=float)
            actual["observation_count"] = int(np.isfinite(y_data).sum())
    else:
        actual["color"] = (_collection_color(artist) or "").lower()
        if observation_count is not None:
            actual["observation_count"] = len(artist.get_offsets())
    build.expected_series.append(expected)
    build.actual_series.append(actual)


def base_figure(specification: dict[str, Any]) -> tuple[Any, Any]:
    requested_font = specification.get("font_path")
    if requested_font:
        if not Path(requested_font).is_file():
            raise DataError(f"Requested font file not found: {requested_font}")
        font_manager.fontManager.addfont(requested_font)
        requested_family = font_manager.FontProperties(fname=requested_font).get_name()
        plt.rcParams["font.family"] = [requested_family, "DejaVu Sans"]
    else:
        plt.rcParams["font.family"] = ["DejaVu Sans"]
    width = float(specification.get("width_in", 7.2))
    height = float(specification.get("height_in", 4.5))
    if not (2.0 <= width <= 20 and 2.0 <= height <= 20):
        raise DataError(f"Figure dimensions {width} × {height} in are outside supported 2–20 in bounds.")
    figure, axis = plt.subplots(figsize=(width, height), dpi=float(specification.get("dpi", 300)), constrained_layout=True)
    axis.grid(axis="y", color="#D9D9D9", linewidth=0.6, alpha=0.7)
    axis.set_axisbelow(True)
    return figure, axis


def apply_panel_title(axis: Any, specification: dict[str, Any], default: str) -> None:
    title = specification.get("title", default)
    panel = specification.get("panel")
    axis.set_title(f"{panel}  {title}" if panel else title, fontsize=11, fontweight="bold")


def finish_axis(axis: Any, specification: dict[str, Any]) -> None:
    if specification.get("log_x"):
        axis.set_xscale("log")
        axis.text(0.01, 0.02, "log x-axis", transform=axis.transAxes, fontsize=8, color="#444444")
    if specification.get("log_y"):
        axis.set_yscale("log")
        axis.text(0.01, 0.02, "log y-axis", transform=axis.transAxes, fontsize=8, color="#444444")
    axis.tick_params(labelsize=9)
    axis.xaxis.label.set_size(10)
    axis.yaxis.label.set_size(10)
    axis.spines[["top", "right"]].set_visible(False)


def place_comparison_legend(figure: Any, axis: Any, build: BuildResult, group: str, error: str, group_labels: list[str]) -> None:
    if not build.expected_series:
        return
    handles = [Line2D([0], [0], color=item["color"], marker=item["marker"], linestyle="none", markersize=6, label=item["label"]) for item in build.expected_series]
    title = f"{group}; points: observations\nlarge mark: mean ± {error}"
    long_labels = max((len(label) for label in group_labels), default=0) > 12
    if len(build.expected_series) > 4 or long_labels:
        columns = 1 if len(build.expected_series) <= 3 else 2 if len(build.expected_series) <= 12 else 3
        figure.legend(handles=handles, title=title, loc="outside upper center", ncols=columns, fontsize=8, title_fontsize=8, frameon=False)
    else:
        axis.legend(handles=handles, title=title, loc="upper left", bbox_to_anchor=(1.02, 1.0), borderaxespad=0, fontsize=8, title_fontsize=8, frameon=False)


def comparison_tick_labels(group_labels: list[str]) -> tuple[list[str], bool]:
    if max((len(label) for label in group_labels), default=0) <= 12:
        return group_labels, len(group_labels) > 6
    # Wrapping preserves every character while keeping adjacent categories apart.
    # The lower bound avoids single-character fragments for denser comparisons.
    width = max(8, min(28, int(84 / max(1, len(group_labels)))))
    return [textwrap.fill(label, width=width, break_long_words=True, break_on_hyphens=False) for label in group_labels], False


def category_labels(values: list[Any]) -> list[str]:
    counts: dict[str, int] = {}
    for value in values:
        counts[str(value)] = counts.get(str(value), 0) + 1
    labels = []
    for value in values:
        text = str(value)
        if counts[text] > 1:
            text = f"{text} [{type(value).__name__}]"
        labels.append(text)
    return labels


def separation_offsets(values: Any, seed: int, width: float = 0.2, avoid_central: bool = False) -> np.ndarray:
    numeric = np.asarray(values, dtype=float)
    count = len(numeric)
    if count <= 1:
        if count == 1 and avoid_central:
            return np.array([(-1 if seed % 2 else 1) * width * 0.75])
        return np.zeros(count)
    if count <= 15:
        order = np.argsort(numeric, kind="stable")
        offsets = np.empty(count, dtype=float)
        if avoid_central and count % 2:
            # Odd grids otherwise place one raw observation at the exact mean x.
            # Keep a clear central gap; alternate the extra side deterministically.
            left_count = count // 2
            positioned = np.concatenate([
                np.linspace(-width, -width / 2, left_count),
                np.linspace(width / 2, width, count - left_count),
            ])
            if seed % 2:
                positioned = -positioned[::-1]
        else:
            positioned = np.linspace(-width, width, count)
        offsets[order] = positioned
        return offsets
    rng = np.random.default_rng(seed)
    if avoid_central:
        return rng.choice(np.array([-1.0, 1.0]), count) * rng.uniform(width / 2, width, count)
    return rng.uniform(-width, width, count)


def build_comparison(frame: pd.DataFrame, specification: dict[str, Any], units: dict[str, str]) -> BuildResult:
    group, value = specification.get("group"), specification.get("value")
    if not group or not value:
        raise DataError("Comparison requires group and value columns.")
    valid, accounting = complete_cases(frame, [group, value], category=group)
    if valid.empty:
        raise DataError("Comparison has no finite complete observations.")
    if valid[group].nunique() > 30:
        raise DataError(f"Comparison has {valid[group].nunique()} categories; refusing an overplotted figure. Provide explicit, task-justified filters or panels.")
    error = specification.get("error", "95% CI")
    stats = group_statistics(valid, group, value, error)
    figure, axis = base_figure(specification)
    build = BuildResult(figure, stats.copy(), {}, {}, bar_axes=[])
    mark = specification.get("mark", "point")
    aggregation = specification.get("aggregation", "mean")
    if aggregation != "mean":
        raise DataError("Comparison currently supports mean aggregation; use composition for counts/sums.")
    groups = stats["group"].tolist()
    group_labels = category_labels(groups)
    positions = np.arange(len(groups))
    raw_observations: list[dict[str, Any]] = []
    for index, row in stats.iterrows():
        color = PALETTE[index % len(PALETTE)]
        marker = MARKERS[index % len(MARKERS)]
        group_value = row["group"]
        subset = valid.loc[valid[group] == group_value]
        if mark == "point":
            jitter = separation_offsets(subset[value], stable_seed(f"{specification.get('id', 'comparison')}:{type(group_value).__name__}:{group_value}", int(specification.get("seed", 20261214))), avoid_central=True)
            raw_artist = axis.scatter(np.full(len(subset), index) + jitter, subset[value].astype(float), s=22, color=color, marker=marker, alpha=0.42, edgecolors="none", zorder=2)
            label = f"{group_labels[index]} (n={int(row['n'])})"
            register_series(build, label, color, marker, raw_artist, observation_count=len(subset))
            for (_, source_row), offset in zip(subset.iterrows(), jitter):
                raw_observations.append({"source_id": source_row[SOURCE_ID], "source_row": int(source_row[ROW_ID]), "group": source_row[group], "series_label": label, "x_position": float(index + offset), "y_value": float(source_row[value]), "color": color.lower(), "marker": marker, "role": "raw observation"})
            mean = float(row["mean"])
            if row["error_low"] is not None and row["error_high"] is not None:
                lower, upper = mean - float(row["error_low"]), float(row["error_high"]) - mean
                axis.errorbar([index], [mean], yerr=np.array([[lower], [upper]]), fmt=marker, markersize=8, markerfacecolor=color, markeredgecolor="black", markeredgewidth=0.7, ecolor="black", elinewidth=1.2, capsize=4, zorder=4)
            else:
                axis.scatter([index], [mean], s=65, color=color, marker=marker, edgecolors="black", linewidths=0.7, zorder=4)
        elif mark == "bar":
            axis.bar(index, float(row["mean"]), width=0.72, color=color, alpha=0.85, edgecolor="black", linewidth=0.5)
            if row["error_low"] is not None and row["error_high"] is not None:
                axis.errorbar([index], [float(row["mean"])], yerr=[[float(row["mean"]) - float(row["error_low"])], [float(row["error_high"]) - float(row["mean"])]], fmt="none", ecolor="black", capsize=4)
        else:
            raise DataError(f"Unsupported comparison mark: {mark}")
    if mark == "bar":
        build.bar_axes.append(axis)
        lower, upper = axis.get_ylim()
        if lower > 0:
            axis.set_ylim(bottom=0)
        if upper < 0:
            axis.set_ylim(top=0)
    build.plot_data["x_position"] = positions
    build.plot_data["series_label"] = [f"{group_labels[index]} (n={int(row['n'])})" for index, row in stats.iterrows()]
    build.plot_data["color"] = [PALETTE[index % len(PALETTE)].lower() for index in range(len(groups))]
    build.plot_data["marker"] = [MARKERS[index % len(MARKERS)] for index in range(len(groups))]
    if raw_observations:
        build.auxiliary_data["observations"] = pd.DataFrame(raw_observations)
    tick_labels, rotate_ticks = comparison_tick_labels(group_labels)
    axis.set_xticks(positions, tick_labels)
    if rotate_ticks:
        plt.setp(axis.get_xticklabels(), rotation=30, ha="right")
    else:
        plt.setp(axis.get_xticklabels(), rotation=0, ha="center")
    axis.set_xlabel(group)
    axis.set_ylabel(axis_label(value, units, specification.get("units")))
    apply_panel_title(axis, specification, f"{value} by {group}")
    if mark == "point":
        place_comparison_legend(figure, axis, build, group, error, group_labels)
    finish_axis(axis, specification)
    inference = perform_inference(valid, group, value, specification.get("inference", {}))
    if inference.get("performed") and len(groups) == 2:
        pair = next((test for test in inference["tests"] if isinstance(test.get("contrast"), list)), None)
        if pair:
            top = max(float(stats["error_high"].max()), float(valid[value].max()))
            span = max(float(valid[value].max()) - float(valid[value].min()), 1e-9)
            y = top + 0.07 * span
            axis.plot([0, 0, 1, 1], [y, y + 0.02 * span, y + 0.02 * span, y], color="black", linewidth=0.8)
            p_value = pair["p_adjusted"]
            if specification.get("inference", {}).get("style") == "stars":
                symbol = "***" if p_value < 0.001 else "**" if p_value < 0.01 else "*" if p_value < 0.05 else "ns"
                annotation = f"{symbol} (Holm-adjusted p={p_value:.4g})" if len(groups) > 2 else f"p={p_value:.4g}"
            else:
                annotation = f"Welch p={p_value:.4g}" if pair["test"].startswith("Welch") else f"Paired t p={p_value:.4g}"
            axis.text(0.5, y + 0.03 * span, annotation, ha="center", va="bottom", fontsize=8)
            axis.set_ylim(top=max(axis.get_ylim()[1], y + 0.15 * span))
    build.mapping = {
        "aggregation": "mean of raw observations per group; duplicates retained unless explicitly changed before this figure",
        "statistics": stats.to_dict(orient="records"),
        "x": {"column": group, "encoding": "categorical position", "label": axis.get_xlabel(), "source_category_labels": group_labels, "display_tick_labels": [text.get_text() for text in axis.get_xticklabels()]},
        "y": {"column": value, "encoding": "observation position and mean position; bar length only when mark=bar", "label": axis.get_ylabel(), "scale": "log" if specification.get("log_y") else "linear", "limits": list(axis.get_ylim())},
        "color_shape": "group; redundant color and marker mapping", "legend": build.expected_series,
        "error_interval": {"definition": error, "source_columns": ["error_low", "error_high"], "n_source": "n"},
        "inference": inference, "observation_accounting": accounting,
    }
    build.caption_facts = {"kind": "comparison", "n": int(accounting["plotted_rows"]), "groups": int(len(groups)), "error": error, "inference": inference, "accounting": accounting, "mark": mark, "duplicate_policy": specification.get("duplicate_policy", "retain")}
    if specification.get("inference", {}).get("requested") and not inference.get("performed"):
        build.uncertainties.append(f"Requested significance analysis was not completed: {inference['reason']}")
    return build


def build_time(frame: pd.DataFrame, specification: dict[str, Any], units: dict[str, str]) -> BuildResult:
    time_column, value, group = specification.get("time"), specification.get("value"), specification.get("group")
    if not time_column or not value:
        raise DataError("Time plot requires time and value columns.")
    needed = [time_column, value] + ([group] if group else [])
    valid, accounting = complete_cases(frame, needed, category=group)
    if valid.empty:
        raise DataError("Time plot has no finite complete observations.")
    if group and valid[group].nunique() > 8:
        raise DataError("Time plot supports at most eight explicitly mapped series; use task-justified panels.")
    keys = [time_column] + ([group] if group else [])
    duplicated_times = bool(valid.duplicated(keys).any())
    aggregation = specification.get("aggregation", "none")
    if aggregation not in {"none", "mean"}:
        raise DataError("Time aggregation must be explicit 'none' or 'mean'; repeated keys are never averaged implicitly.")
    observation_unit = specification.get("observation_unit") or specification.get("inference", {}).get("observation_unit")
    repeat_structure = specification.get("repeat_structure")
    semantic_text = json.dumps(json_safe(repeat_structure), ensure_ascii=False) if isinstance(repeat_structure, (dict, list)) else str(repeat_structure or "")
    independent_repeat = bool(
        specification.get("inference", {}).get("design") == "independent"
        or re.search(r"independent|独立", str(observation_unit or "") + " " + semantic_text, re.I)
        or (isinstance(repeat_structure, dict) and repeat_structure.get("independent_replicates") is True)
    )
    can_aggregate = duplicated_times and aggregation == "mean" and bool(observation_unit) and bool(repeat_structure) and independent_repeat
    degraded_repeats = duplicated_times and not can_aggregate
    error = specification.get("error", "95% CI")
    if can_aggregate:
        stats = time_statistics(valid, time_column, value, group, error)
        aggregated = True
    else:
        stats = valid[[SOURCE_ID, ROW_ID] + needed].copy()
        stats["n"] = 1
        stats["mean"] = stats[value].astype(float)
        stats["error_definition"] = "none (unaggregated observations)"
        stats["source_rows"] = stats[ROW_ID].astype(int).astype(str)
        stats = stats.sort_values(keys, kind="stable")
        aggregated = False
    figure, axis = base_figure(specification)
    build = BuildResult(figure, stats.copy(), {}, {})
    group_values = valid[group].drop_duplicates().tolist() if group else [None]
    group_labels = category_labels(group_values)
    gap_records: list[dict[str, Any]] = []
    for index, group_value in enumerate(group_values):
        color, marker, linestyle = PALETTE[index % len(PALETTE)], MARKERS[index % len(MARKERS)], LINESTYLES[index % len(LINESTYLES)]
        subset = stats if group is None else stats.loc[stats[group] == group_value]
        subset = subset.sort_values(time_column, kind="stable")
        raw_group = frame if group is None else frame.loc[frame[group] == group_value]
        valid_group = valid if group is None else valid.loc[valid[group] == group_value]
        observed_times = valid_group[time_column].dropna().drop_duplicates()
        if not observed_times.empty:
            lower, upper = observed_times.min(), observed_times.max()
            global_times = frame[time_column].dropna().drop_duplicates().sort_values(kind="stable")
            expected_times = global_times.loc[(global_times >= lower) & (global_times <= upper)]
            observed_set = set(observed_times.tolist())
            gap_times = [item for item in expected_times.tolist() if item not in observed_set]
            for gap_time in gap_times:
                source_rows = raw_group.loc[raw_group[time_column] == gap_time, ROW_ID].astype(int).tolist()
                gap_records.append({"group": json_safe(group_value), "time": json_safe(gap_time), "source_rows": source_rows, "reason": "No finite complete observation at this task-observed time key; line interrupted without interpolation."})
        else:
            expected_times = pd.Series([], dtype=valid[time_column].dtype)
        label = group_labels[index] if group is not None else value
        if degraded_repeats:
            artist = axis.scatter(subset[time_column], subset["mean"].astype(float), color=color, marker=marker, s=34, alpha=0.75, edgecolors="black", linewidths=0.25, label=label)
            register_series(build, label, color, marker, artist, observation_count=len(subset))
        else:
            if gap_records and any(record["group"] == json_safe(group_value) for record in gap_records):
                lookup = subset.set_index(time_column)["mean"]
                y_values = [float(lookup[item]) if item in lookup.index else np.nan for item in expected_times.tolist()]
                x_values = expected_times
            else:
                x_values = subset[time_column]
                y_values = subset["mean"].astype(float).to_numpy()
            line_list = axis.plot(x_values, y_values, color=color, marker=marker, linestyle=linestyle, linewidth=1.5, markersize=4, label=label)
            if aggregated and "error_low" in subset:
                lower_error = pd.to_numeric(subset["error_low"], errors="coerce")
                upper_error = pd.to_numeric(subset["error_high"], errors="coerce")
                mask = lower_error.notna() & upper_error.notna()
                if mask.any():
                    x_band_values = subset[time_column].loc[mask]
                    x_band = x_band_values.to_numpy() if pd.api.types.is_datetime64_any_dtype(x_band_values) else x_band_values.astype(float).to_numpy()
                    axis.fill_between(x_band, lower_error.loc[mask].astype(float), upper_error.loc[mask].astype(float), color=color, alpha=0.16, linewidth=0)
            register_series(build, label, color, marker, line_list[0], linestyle, observation_count=len(subset))
    axis.set_xlabel(time_column if pd.api.types.is_datetime64_any_dtype(valid[time_column]) else axis_label(time_column, units, specification.get("units")))
    axis.set_ylabel(axis_label(value, units, specification.get("units")))
    apply_panel_title(axis, specification, f"{value} over {time_column}")
    if group:
        axis.legend(title=group, fontsize=8, title_fontsize=8, frameon=False)
    finish_axis(axis, specification)
    if aggregated:
        aggregation_text = "explicit mean at repeated time/group keys; independent replicate semantics established"
    elif degraded_repeats:
        aggregation_text = "none; repeated time/group keys preserved as unaggregated raw points without connecting lines"
    else:
        aggregation_text = "none; one line through chronologically ordered observations with gaps at missing time keys"
    build.mapping = {
        "aggregation": aggregation_text,
        "aggregation_requested": aggregation,
        "repeat_structure": json_safe(repeat_structure),
        "independent_replicate_unit": observation_unit if aggregated else None,
        "statistics": stats.to_dict(orient="records"),
        "x": {"column": time_column, "encoding": "chronological ordered position", "label": axis.get_xlabel(), "scale": "log" if specification.get("log_x") else "linear"},
        "y": {"column": value, "encoding": "mean position" if aggregated else "observation position", "label": axis.get_ylabel(), "scale": "log" if specification.get("log_y") else "linear", "limits": list(axis.get_ylim())},
        "color_shape_line": build.expected_series,
        "error_interval": {"definition": error if aggregated else "none (unaggregated observations)", "source_columns": ["error_low", "error_high"] if aggregated else [], "independent_replicate_unit": observation_unit if aggregated else None, "repeat_structure": json_safe(repeat_structure) if aggregated else None},
        "line_gaps": gap_records,
        "observation_accounting": accounting,
    }
    build.caption_facts = {"kind": "time", "n": int(accounting["plotted_rows"]), "groups": len(group_values), "aggregated": aggregated, "degraded_repeats": degraded_repeats, "aggregation_requested": aggregation, "error": error if aggregated else "none", "accounting": accounting, "line_gaps": gap_records, "observation_unit": observation_unit, "repeat_structure": json_safe(repeat_structure)}
    if aggregated:
        build.extra_changes.append({"action": "aggregate_repeated_time_keys", "reason": "The specification explicitly requested mean aggregation and established independent replicate unit/repeat structure; raw source rows remain in plot-data.", "affected_rows": int(accounting["plotted_rows"])})
    elif degraded_repeats:
        build.extra_changes.append({"action": "preserve_unaggregated_repeated_time_keys", "reason": "Repeated keys were not silently averaged; raw points are shown without lines pending explicit aggregation and independent replicate semantics.", "affected_rows": int(accounting["plotted_rows"])})
        build.uncertainties.append("Repeated time/group keys require review: aggregation='mean' plus a declared independent replicate observation_unit and repeat_structure are required before averaging or computing intervals. Raw unaggregated points are preserved without connecting lines.")
    if gap_records:
        build.mapping["line_gap_count"] = len(gap_records)
    return build


def build_distribution(frame: pd.DataFrame, specification: dict[str, Any], units: dict[str, str]) -> BuildResult:
    value, group = specification.get("value"), specification.get("group")
    if not value:
        raise DataError("Distribution requires a value column.")
    needed = [value] + ([group] if group else [])
    valid, accounting = complete_cases(frame, needed, category=group)
    if valid.empty:
        raise DataError("Distribution has no finite non-missing values.")
    if group and valid[group].nunique() > 6:
        raise DataError("Distribution supports at most six groups without task-justified panels.")
    figure, axis = base_figure(specification)
    records: list[dict[str, Any]] = []
    build = BuildResult(figure, pd.DataFrame(), {}, {}, bar_axes=[])
    groups = valid[group].drop_duplicates().tolist() if group else [None]
    group_labels = category_labels(groups) if group else ["All observations"]
    small_sample = any(len(valid if item is None else valid.loc[valid[group] == item]) < 5 for item in groups)
    for index, group_value in enumerate(groups):
        color, marker = PALETTE[index % len(PALETTE)], MARKERS[index % len(MARKERS)]
        subset = valid if group_value is None else valid.loc[valid[group] == group_value]
        values = subset[value].astype(float)
        label = f"{group_labels[index]} (n={len(subset)})" if group else f"Observations (n={len(subset)})"
        if small_sample:
            y_values = index + separation_offsets(values, stable_seed(f"distribution:{type(group_value).__name__}:{group_value}", int(specification.get("seed", 20261214))), width=0.16)
            artist = axis.scatter(values, y_values, color=color, marker=marker, s=45, alpha=0.75, edgecolors="black", linewidths=0.3, label=label)
            register_series(build, label, color, marker, artist, observation_count=len(subset))
            for source_index, source_row in subset.iterrows():
                records.append({"group": group_value, "value": float(source_row[value]), "source_rows": str(int(source_row[ROW_ID])), "representation": "individual observation"})
        else:
            counts, edges, patches = axis.hist(values, bins="auto", color=color, alpha=0.38 if group else 0.75, edgecolor=color, linewidth=1.3, label=label)
            expected = {"label": label, "color": color.lower()}
            actual = {"label": label, "color": matplotlib.colors.to_hex(patches[0].get_facecolor(), keep_alpha=False).lower()}
            build.expected_series.append(expected)
            build.actual_series.append(actual)
            for bin_index, count in enumerate(counts):
                mask = (values >= edges[bin_index]) & (values < edges[bin_index + 1])
                if bin_index == len(counts) - 1:
                    mask |= values == edges[-1]
                rows = subset.loc[mask, ROW_ID].astype(int).tolist()
                records.append({"group": group_value, "bin_low": float(edges[bin_index]), "bin_high": float(edges[bin_index + 1]), "count": int(count), "source_rows": ";".join(map(str, rows)), "representation": "histogram count"})
    build.plot_data = pd.DataFrame(records)
    if small_sample:
        axis.set_yticks(np.arange(len(groups)), group_labels)
        axis.set_ylabel(group or "Observations")
    else:
        axis.set_ylabel("Count (observations)")
        axis.set_ylim(bottom=0)
        build.bar_axes.append(axis)
    axis.set_xlabel(axis_label(value, units, specification.get("units")))
    apply_panel_title(axis, specification, f"Distribution of {value}")
    if group:
        axis.legend(title=group, fontsize=8, title_fontsize=8, frameon=False)
    finish_axis(axis, specification)
    summary = []
    for group_value in groups:
        subset = valid if group_value is None else valid.loc[valid[group] == group_value]
        values = subset[value].astype(float)
        summary.append({"group": json_safe(group_value), "n": int(len(values)), "mean": float(values.mean()), "sd": float(values.std(ddof=1)) if len(values) > 1 else None, "median": float(values.median()), "min": float(values.min()), "max": float(values.max())})
    build.mapping = {
        "aggregation": "histogram counts; every source row assigned to one bin" if not small_sample else "none; individual observations shown because at least one group has n < 5",
        "statistics": summary, "x": {"column": value, "label": axis.get_xlabel(), "scale": "log" if specification.get("log_x") else "linear"},
        "y": {"encoding": "bin count" if not small_sample else "group with deterministic jitter only for separation", "label": axis.get_ylabel(), "limits": list(axis.get_ylim())},
        "color_shape": build.expected_series, "observation_accounting": accounting,
    }
    build.caption_facts = {"kind": "distribution", "n": int(accounting["plotted_rows"]), "groups": len(groups), "small_sample": small_sample, "summary": summary, "accounting": accounting}
    return build


def build_correlation(frame: pd.DataFrame, specification: dict[str, Any], units: dict[str, str]) -> BuildResult:
    x, y, group = specification.get("x"), specification.get("y"), specification.get("group")
    if not x or not y:
        raise DataError("Correlation requires x and y columns.")
    needed = [x, y] + ([group] if group else [])
    valid, accounting = complete_cases(frame, needed, category=group)
    if valid.empty:
        raise DataError("Correlation has no finite complete x/y pair.")
    figure, axis = base_figure(specification)
    build = BuildResult(figure, valid[[SOURCE_ID, ROW_ID] + needed].copy(), {}, {})
    color_scale = None
    if group and pd.api.types.is_numeric_dtype(valid[group]):
        vmin, vmax = float(valid[group].min()), float(valid[group].max())
        if vmin == vmax:
            raise DataError("Continuous color variable has zero range.")
        artist = axis.scatter(valid[x].astype(float), valid[y].astype(float), c=valid[group].astype(float), cmap="viridis", vmin=vmin, vmax=vmax, s=38, alpha=0.75, edgecolors="black", linewidths=0.25)
        colorbar = figure.colorbar(artist, ax=axis, pad=0.02)
        colorbar.set_label(axis_label(group, units, specification.get("units")))
        color_scale = {"column": group, "type": "continuous sequential", "cmap": "viridis", "vmin": vmin, "vmax": vmax, "direction": "low values dark to high values light", "label": colorbar.get_label()}
    else:
        groups = valid[group].drop_duplicates().tolist() if group else [None]
        group_labels = category_labels(groups)
        if len(groups) > 8:
            raise DataError("Correlation supports at most eight categorical color/marker series; use task-justified panels or a continuous color mapping.")
        for index, group_value in enumerate(groups):
            subset = valid if group_value is None else valid.loc[valid[group] == group_value]
            color, marker = PALETTE[index % len(PALETTE)], MARKERS[index % len(MARKERS)]
            label = f"{group_labels[index]} (n={len(subset)})" if group else f"Paired observations (n={len(subset)})"
            artist = axis.scatter(subset[x].astype(float), subset[y].astype(float), color=color, marker=marker, s=38, alpha=0.72, edgecolors="black", linewidths=0.25, label=label)
            register_series(build, label, color, marker, artist, observation_count=len(subset))
        if group:
            axis.legend(title=group, fontsize=8, title_fontsize=8, frameon=False)
    axis.set_xlabel(axis_label(x, units, specification.get("units")))
    axis.set_ylabel(axis_label(y, units, specification.get("units")))
    apply_panel_title(axis, specification, f"{y} versus {x}")
    finish_axis(axis, specification)
    statistic = correlation_statistic(valid, x, y, specification.get("statistic", "none"))
    build.mapping = {
        "aggregation": "none; complete x/y pairs plotted directly", "statistics": statistic,
        "x": {"column": x, "label": axis.get_xlabel(), "scale": "log" if specification.get("log_x") else "linear", "limits": list(axis.get_xlim())},
        "y": {"column": y, "label": axis.get_ylabel(), "scale": "log" if specification.get("log_y") else "linear", "limits": list(axis.get_ylim())},
        "color_shape": color_scale or build.expected_series, "observation_accounting": accounting,
    }
    build.caption_facts = {"kind": "correlation", "n": int(accounting["plotted_rows"]), "statistic": statistic, "accounting": accounting, "color_scale": color_scale}
    if statistic.get("requested") and not statistic.get("computed"):
        build.uncertainties.append(f"Requested correlation statistic was not completed: {statistic.get('reason')}")
    return build


def build_composition(frame: pd.DataFrame, specification: dict[str, Any], units: dict[str, str]) -> BuildResult:
    category, value = specification.get("category"), specification.get("value")
    aggregation = specification.get("aggregation", "count")
    if not category:
        raise DataError("Composition requires a category column.")
    needed = [category] + ([value] if aggregation != "count" else [])
    if aggregation != "count" and not value:
        raise DataError("Non-count composition requires a value column.")
    valid, accounting = complete_cases(frame, needed, category=category)
    if valid.empty:
        raise DataError("Composition has no finite complete category rows.")
    records: list[dict[str, Any]] = []
    changes: list[dict[str, Any]] = []
    for category_value, subset in valid.groupby(category, sort=False, dropna=True):
        if aggregation == "count":
            magnitude = float(len(subset))
        elif aggregation == "sum":
            magnitude = float(subset[value].astype(float).sum())
        elif aggregation == "mean":
            magnitude = float(subset[value].astype(float).mean())
        else:
            raise DataError(f"Unsupported composition aggregation: {aggregation}")
        records.append({"category": json_safe(category_value), "value": magnitude, "n": int(len(subset)), "percent_of_valid_rows": 100 * len(subset) / len(valid), "source_rows": ";".join(map(str, subset[ROW_ID].astype(int).tolist()))})
    stats = pd.DataFrame(records).sort_values("value", ascending=False, kind="stable").reset_index(drop=True)
    original_categories = len(stats)
    if len(stats) > 20:
        retained, remainder = stats.iloc[:19].copy(), stats.iloc[19:]
        source_rows = ";".join(remainder["source_rows"].tolist())
        if aggregation == "mean":
            magnitude = float(np.average(remainder["value"], weights=remainder["n"]))
        else:
            magnitude = float(remainder["value"].sum())
        other = pd.DataFrame([{"category": f"Other ({len(remainder)} categories)", "value": magnitude, "n": int(remainder["n"].sum()), "percent_of_valid_rows": float(remainder["percent_of_valid_rows"].sum()), "source_rows": source_rows}])
        stats = pd.concat([retained, other], ignore_index=True)
        changes.append({"action": "combine_composition_remainder", "original_categories": original_categories, "retained_categories": 19, "combined_categories": int(len(remainder)), "affected_rows": int(remainder["n"].sum()), "reason": "Bounded display at 20 bars; remainder is explicitly aggregated, not dropped, with all source rows retained."})
    stats = stats.iloc[::-1].reset_index(drop=True)
    figure, axis = base_figure(specification)
    build = BuildResult(figure, stats.copy(), {}, {}, bar_axes=[axis], extra_changes=changes)
    positions = np.arange(len(stats))
    artist = axis.barh(positions, stats["value"].astype(float), color=PALETTE[0], edgecolor="black", linewidth=0.45, alpha=0.85)
    axis.set_yticks(positions, category_labels(stats["category"].tolist()))
    computed = "Count (rows)" if aggregation == "count" else axis_label(value, units, specification.get("units"))
    axis.set_xlabel(computed)
    axis.set_ylabel(category)
    lower, upper = axis.get_xlim()
    if lower > 0:
        axis.set_xlim(left=0)
    if upper < 0:
        axis.set_xlim(right=0)
    if len(stats) <= 12:
        for patch, magnitude in zip(artist, stats["value"]):
            x_text = patch.get_width()
            axis.annotate(f"{magnitude:.4g}", (x_text, patch.get_y() + patch.get_height() / 2), xytext=(3 if magnitude >= 0 else -3, 0), textcoords="offset points", va="center", ha="left" if magnitude >= 0 else "right", fontsize=8)
    apply_panel_title(axis, specification, f"{aggregation} by {category}")
    axis.grid(axis="x", color="#D9D9D9", linewidth=0.6, alpha=0.7)
    axis.grid(axis="y", visible=False)
    finish_axis(axis, specification)
    build.expected_series = [{"label": aggregation, "color": PALETTE[0].lower()}]
    build.actual_series = [{"label": aggregation, "color": matplotlib.colors.to_hex(artist[0].get_facecolor(), keep_alpha=False).lower()}]
    build.mapping = {
        "aggregation": f"{aggregation} per category; horizontal bars start at zero", "statistics": stats.to_dict(orient="records"),
        "x": {"encoding": "bar length from zero", "label": axis.get_xlabel(), "scale": "log" if specification.get("log_x") else "linear", "limits": list(axis.get_xlim())},
        "y": {"column": category, "encoding": "unordered category position, sorted by magnitude", "label": axis.get_ylabel()},
        "color": "single hue because category identity is already encoded by y position", "observation_accounting": accounting,
        "category_display": {"original_categories": original_categories, "displayed_bars": len(stats), "remainder_combined": original_categories > 20},
    }
    build.caption_facts = {"kind": "composition", "n": int(accounting["plotted_rows"]), "groups": original_categories, "aggregation": aggregation, "accounting": accounting, "remainder_combined": original_categories > 20}
    return build


BUILDERS = {"comparison": build_comparison, "time": build_time, "distribution": build_distribution, "correlation": build_correlation, "composition": build_composition}


def check_log_request(frame: pd.DataFrame, specification: dict[str, Any]) -> None:
    kind = specification.get("type")
    x = specification.get("x") or specification.get("time")
    y = specification.get("y") or specification.get("value")
    if kind == "distribution":
        x, y = specification.get("value"), None
    if kind == "composition" and (specification.get("log_x") or specification.get("log_y")):
        raise DataError("Log-scaled zero-baseline bars are not supported; use a position/dot encoding with an explicit rationale instead.")
    if kind == "comparison" and specification.get("mark") == "bar" and specification.get("log_y"):
        raise DataError("A log y-axis is incompatible with the required zero baseline for bar length; use points/intervals instead.")
    required_by_kind = {
        "comparison": [specification.get("group"), specification.get("value")],
        "time": [specification.get("time"), specification.get("value"), specification.get("group")],
        "distribution": [specification.get("value"), specification.get("group")],
        "correlation": [specification.get("x"), specification.get("y"), specification.get("group")],
    }
    required = [column for column in required_by_kind.get(kind, []) if column]
    valid, _ = complete_cases(frame, required)
    if kind == "time" and specification.get("log_x") and pd.api.types.is_datetime64_any_dtype(valid[specification.get("time")]):
        raise DataError("Datetime x-axis cannot be placed on a numeric log scale.")
    check_log_values(valid, x, y, bool(specification.get("log_x")), bool(specification.get("log_y")))


def collect_text(figure: Any) -> list[Any]:
    inactive_ticks: set[Any] = set()
    for axis in figure.axes:
        for labels, locations, limits in (
            (axis.get_xticklabels(), axis.get_xticks(), axis.get_xlim()),
            (axis.get_yticklabels(), axis.get_yticks(), axis.get_ylim()),
        ):
            lower, upper = min(limits), max(limits)
            for text, location in zip(labels, locations):
                if location < lower - 1e-12 or location > upper + 1e-12:
                    inactive_ticks.add(text)
    texts = []
    for text in figure.findobj(match=matplotlib.text.Text):
        if text not in inactive_ticks and text.get_visible() and text.get_text():
            texts.append(text)
    return texts


def font_paths_for_text(texts: list[Any], requested_font: str | None = None) -> tuple[list[str], list[str]]:
    if requested_font:
        path = Path(requested_font)
        if not path.is_file():
            raise DataError(f"Requested font file not found: {requested_font}")
        paths = [str(path)]
    else:
        paths = []
        for family in ("Noto Sans CJK JP", "Noto Sans CJK SC", "WenQuanYi Zen Hei", "DejaVu Sans"):
            try:
                path = font_manager.findfont(family, fallback_to_default=False)
                if path not in paths:
                    paths.append(path)
            except ValueError:
                continue
    if not paths:
        raise DataError("No usable font found.")
    missing: set[str] = set()
    fonts = [matplotlib.ft2font.FT2Font(path) for path in paths]
    content = "".join(text.get_text() for text in texts)
    for character in sorted(set(content)):
        if character.isspace() or ord(character) < 32:
            continue
        if not any(font.get_char_index(ord(character)) != 0 for font in fonts):
            missing.add(character)
    return paths, sorted(missing)


def legend_artist_overlaps(figure: Any, renderer: Any) -> list[str]:
    """Detect actual legend/data intersections in display coordinates."""
    legends = [axis.get_legend() for axis in figure.axes if axis.get_legend() is not None]
    legends += list(figure.legends)
    collisions: list[str] = []
    for legend_index, legend in enumerate(legends, start=1):
        legend_box = legend.get_window_extent(renderer=renderer)
        padded = matplotlib.transforms.Bbox.from_extents(legend_box.x0 - 4, legend_box.y0 - 4, legend_box.x1 + 4, legend_box.y1 + 4)
        for axis in figure.axes:
            for line in axis.lines:
                if not line.get_visible():
                    continue
                path = line.get_path().transformed(line.get_transform())
                if len(path.vertices) and path.intersects_bbox(padded, filled=False):
                    collisions.append(f"legend {legend_index} / line {line.get_label()}")
            for collection in axis.collections:
                if not collection.get_visible():
                    continue
                offsets = np.asarray(collection.get_offsets())
                if offsets.size:
                    points = collection.get_offset_transform().transform(offsets.reshape(-1, 2))
                    if any(padded.contains(float(x), float(y)) for x, y in points):
                        collisions.append(f"legend {legend_index} / points {collection.get_label()}")
                elif not isinstance(collection, matplotlib.collections.PathCollection):
                    for path in collection.get_paths():
                        transformed = path.transformed(collection.get_transform())
                        if len(transformed.vertices) and transformed.intersects_bbox(padded, filled=True):
                            collisions.append(f"legend {legend_index} / filled artist {collection.get_label()}")
            for patch in axis.patches:
                if patch.get_visible() and patch.get_window_extent(renderer=renderer).overlaps(padded):
                    collisions.append(f"legend {legend_index} / patch {patch.get_label()}")
    return sorted(set(collisions))[:30]


def visual_audit(figure: Any, dpi: int, requested_font: str | None = None) -> dict[str, Any]:
    figure.canvas.draw()
    renderer = figure.canvas.get_renderer()
    figure_box = figure.bbox
    texts = collect_text(figure)
    font_paths, missing_glyphs = font_paths_for_text(texts, requested_font)
    clipping: list[str] = []
    boxes: list[tuple[str, Any]] = []
    for text in texts:
        try:
            box = text.get_window_extent(renderer=renderer)
        except Exception:
            continue
        if not np.isfinite(box.extents).all() or box.width <= 0 or box.height <= 0:
            continue
        label = text.get_text().replace("\n", " ")[:100]
        boxes.append((label, box))
        if box.x0 < figure_box.x0 - 8 or box.y0 < figure_box.y0 - 8 or box.x1 > figure_box.x1 + 8 or box.y1 > figure_box.y1 + 8:
            clipping.append(label)
    overlaps: list[str] = []
    # Tick-label collisions are the most actionable automatic overlap signal.
    active_texts = set(texts)
    for axis in figure.axes:
        tick_texts = [text for text in list(axis.get_xticklabels()) + list(axis.get_yticklabels()) if text in active_texts and text.get_visible() and text.get_text()]
        tick_boxes = [(text.get_text(), text.get_window_extent(renderer=renderer)) for text in tick_texts]
        for left in range(len(tick_boxes)):
            for right in range(left + 1, len(tick_boxes)):
                intersection = tick_boxes[left][1].overlaps(tick_boxes[right][1])
                if intersection:
                    overlaps.append(f"{tick_boxes[left][0]!r} / {tick_boxes[right][0]!r}")
    cjk_font_assignments = [{"text": text.get_text()[:80], "fontfamily": [str(item) for item in text.get_fontfamily()]} for text in texts if re.search(r"[\u3400-\u9fff\uf900-\ufaff]", text.get_text())]
    expected_series = getattr(figure, "_sciviz_expected_series", [])
    colors = [item["color"] for item in expected_series if item.get("color")]
    legends = [axis.get_legend() for axis in figure.axes if axis.get_legend() is not None] + list(figure.legends)
    legend_labels = [text.get_text() for legend in legends for text in legend.get_texts()]
    legend_data_overlaps = legend_artist_overlaps(figure, renderer)
    font_sizes = [float(text.get_fontsize()) for text in texts]
    expected_labels = [item["label"] for item in expected_series]
    legend_errors: list[str] = []
    if len(expected_labels) > 1 and legend_labels != expected_labels:
        legend_errors.append(f"Legend labels {legend_labels!r} do not match ordered series {expected_labels!r}.")
    return {
        "font_paths": font_paths,
        "missing_glyphs": missing_glyphs,
        "clipped_text_candidates": sorted(set(clipping)),
        "tick_overlap_candidates": sorted(set(overlaps))[:30],
        "canvas_pixels": [int(figure_box.width), int(figure_box.height)],
        "requested_dpi": dpi,
        "visual_audit_scope": "Automatic text bounds, tick collision, glyph, minimum-font and legend/data intersection checks; final raster/PDF preview still requires visual viewing.",
        "palette_series_count": len(colors),
        "legend_labels": legend_labels,
        "expected_series_labels": expected_labels,
        "legend_errors": legend_errors,
        "legend_data_overlap_candidates": legend_data_overlaps,
        "minimum_font_size_pt": min(font_sizes) if font_sizes else None,
        "cjk_font_assignments": cjk_font_assignments,
    }


def validate_png(path: Path, expected_width: int, expected_height: int, expected_dpi: int) -> dict[str, Any]:
    with Image.open(path) as image:
        image.load()
        width, height = image.size
        dpi = image.info.get("dpi", (None, None))
        mode = image.mode
    if abs(width - expected_width) > 1 or abs(height - expected_height) > 1:
        raise DataError(f"PNG pixel mismatch: got {width}×{height}, expected {expected_width}×{expected_height} within ±1 pixel for inch-to-pixel rounding.")
    measured_dpi = float(dpi[0]) if dpi and dpi[0] else None
    if measured_dpi is None or abs(measured_dpi - expected_dpi) > 1.0:
        raise DataError(f"PNG DPI metadata mismatch: {measured_dpi} versus requested {expected_dpi}.")
    if expected_dpi >= 300 and measured_dpi < 299:
        raise DataError("PNG does not meet the requested 300 dpi export.")
    with path.open("rb") as handle:
        header = handle.read(24)
    if header[:8] != b"\x89PNG\r\n\x1a\n" or struct.unpack(">II", header[16:24]) != (width, height):
        raise DataError("PNG header validation failed.")
    return {"width_px": width, "height_px": height, "expected_width_px": expected_width, "expected_height_px": expected_height, "pixel_rounding_tolerance": 1, "physical_width_in": width / measured_dpi, "physical_height_in": height / measured_dpi, "dpi_x": measured_dpi, "dpi_y": float(dpi[1]), "mode": mode}


def validate_vector(path: Path, fmt: str) -> dict[str, Any]:
    if path.stat().st_size < 100:
        raise DataError(f"{fmt.upper()} output is unexpectedly small.")
    if fmt == "svg":
        import xml.etree.ElementTree as ET
        root = ET.parse(path).getroot()
        if not root.tag.endswith("svg"):
            raise DataError("SVG root element is invalid.")
        return {"root": "svg", "viewBox": root.attrib.get("viewBox"), "width": root.attrib.get("width"), "height": root.attrib.get("height")}
    with path.open("rb") as handle:
        if handle.read(5) != b"%PDF-":
            raise DataError("PDF header is invalid.")
    result: dict[str, Any] = {"header": "PDF"}
    pdffonts = shutil.which("pdffonts")
    if pdffonts:
        completed = subprocess.run([pdffonts, str(path)], capture_output=True, text=True, timeout=30)
        result["pdffonts_exit_code"] = completed.returncode
        result["pdffonts"] = completed.stdout.splitlines()
        if completed.returncode != 0:
            raise DataError(f"pdffonts failed: {completed.stderr.strip()}")
        font_lines = [line for line in completed.stdout.splitlines()[2:] if line.strip()]
        embedding = [re.search(r"\s+(yes|no)\s+(?:yes|no)\s+(?:yes|no)\s+\d+\s+\d+\s*$", line) for line in font_lines]
        if font_lines and not all(match and match.group(1) == "yes" for match in embedding):
            result["font_embedding_warning"] = "At least one font lacks a confirmed emb=yes field; inspect the recorded pdffonts output."
            raise DataError(result["font_embedding_warning"])
    else:
        result["pdffonts"] = "unavailable; PDF font embedding not independently checked"
    return result


def configure_content_font(figure: Any, requested_font: str | None) -> None:
    if requested_font:
        return
    texts = list(figure.findobj(match=matplotlib.text.Text))
    content = "".join(text.get_text() for text in texts)
    if re.search(r"[\u3400-\u9fff\uf900-\ufaff]", content):
        for family in ("Noto Sans CJK JP", "Noto Sans CJK SC", "WenQuanYi Zen Hei"):
            try:
                font_manager.findfont(family, fallback_to_default=False)
                plt.rcParams["font.family"] = [family, "DejaVu Sans"]
                for text in texts:
                    if re.search(r"[\u3400-\u9fff\uf900-\ufaff]", text.get_text()):
                        text.set_fontfamily([family, "DejaVu Sans"])
                return
            except ValueError:
                continue
    plt.rcParams["font.family"] = ["DejaVu Sans"]


def export_figure(build: BuildResult, figure_id: str, specification: dict[str, Any], work: Path, output: Path, run_started: float) -> tuple[list[dict[str, Any]], dict[str, Any], list[str]]:
    formats = specification.get("formats", ["png", "svg"])
    formats = [fmt for fmt in ["png", "svg", "pdf"] if fmt in formats]
    if "png" not in formats:
        formats.insert(0, "png")
    dpi = int(specification.get("dpi", 300))
    figure = build.figure
    configure_content_font(figure, specification.get("font_path"))
    figure._sciviz_expected_series = build.expected_series
    audit = visual_audit(figure, dpi, specification.get("font_path"))
    if audit["missing_glyphs"]:
        raise DataError("Missing font glyphs: " + " ".join(audit["missing_glyphs"]))
    if audit["clipped_text_candidates"]:
        raise DataError("Text extends outside the canvas: " + "; ".join(audit["clipped_text_candidates"][:5]))
    if audit["legend_errors"]:
        raise DataError("Legend validation failed: " + " ".join(audit["legend_errors"]))
    encoding_errors = validate_series_encoding(build.expected_series, build.actual_series)
    baseline_errors = validate_bar_baseline(build.bar_axes)
    if encoding_errors or baseline_errors:
        raise DataError("Encoding validation failed: " + " ".join(encoding_errors + baseline_errors))
    audit["encoding_errors"] = encoding_errors
    audit["bar_baseline_errors"] = baseline_errors
    audit["observed_series"] = build.actual_series
    temp_dir = work / "exports" / uuid.uuid4().hex
    temp_dir.mkdir(parents=True, exist_ok=False)
    records: list[dict[str, Any]] = []
    errors: list[str] = []
    expected_width = int(round(float(specification.get("width_in", 7.2)) * dpi))
    expected_height = int(round(float(specification.get("height_in", 4.5)) * dpi))
    try:
        for fmt in formats:
            target = output / "figures" / f"{figure_id}.{fmt}"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.unlink(missing_ok=True)
            temp_path = temp_dir / target.name
            try:
                figure.savefig(temp_path, format=fmt, dpi=dpi, facecolor="white")
                if not temp_path.is_file() or temp_path.stat().st_mtime < run_started - 1:
                    raise DataError("Exporter did not create a fresh output file.")
                if fmt == "png":
                    export_check = validate_png(temp_path, expected_width, expected_height, dpi)
                else:
                    export_check = validate_vector(temp_path, fmt)
                temp_path.replace(target)
                records.append({"format": fmt, "path": str(target.relative_to(output)), "bytes": int(target.stat().st_size), "sha256": sha256_file(target), "mtime_ns": int(target.stat().st_mtime_ns), "checks": export_check})
            except Exception as exc:
                temp_path.unlink(missing_ok=True)
                target.unlink(missing_ok=True)
                errors.append(f"{fmt}: {type(exc).__name__}: {exc}")
    finally:
        try:
            temp_dir.rmdir()
        except OSError:
            pass
    return records, audit, errors


def write_caption_index(output: Path, captions: list[dict[str, Any]]) -> None:
    lines = ["# Figure captions", ""]
    if not captions:
        lines.extend(["No figure caption has been completed; inspect result.json for the current failure or checkpoint status.", ""])
    for caption in captions:
        lines.extend([f"## {caption['figure_id']}", "", caption["text"], ""])
    (output / "captions.md").write_text("\n".join(lines), encoding="utf-8")


def interval_definition_text(error: str) -> str:
    normalized = error.lower()
    if normalized in {"95% ci", "95%ci"}:
        return "Error bars are two-sided Student-t 95% confidence intervals: mean ± t(0.975, n−1) × SE, where SE = sample SD/√n and sample SD uses n−1."
    if normalized == "sd":
        return "Error bars are ±1 sample standard deviation (SD, n−1 denominator)."
    if normalized == "se":
        return "Error bars are ±1 standard error of the mean (SE = sample SD/√n, with sample SD using n−1)."
    return f"Error bars: {error}."


def caption_text(figure_id: str, specification: dict[str, Any], build: BuildResult, source: TableData, source_hash: str, exports: list[dict[str, Any]]) -> str:
    facts = build.caption_facts
    kind = facts["kind"]
    title = specification.get("title") or figure_id.replace("_", " ")
    n = facts["n"]
    accounting = facts["accounting"]
    denominator = accounting["rows_after_filter"]
    excluded = accounting["excluded_missing_rows"]
    excluded_nonfinite = accounting.get("excluded_nonfinite_rows", 0)
    source_phrase = f"Source: {source.source_path.name}, table/query {source.table_id}, SHA-256 {source_hash}; plot-data retain one-based source row identifiers."
    observation_unit = specification.get("observation_unit") or specification.get("inference", {}).get("observation_unit") or "row (observation unit not further specified)"
    object_by_kind = {
        "comparison": f"{specification.get('value')} across unordered {specification.get('group')} categories (table {source.table_id})",
        "time": f"{specification.get('value')} over {specification.get('time')} (table {source.table_id})",
        "distribution": f"distribution of {specification.get('value')} (table {source.table_id})",
        "correlation": f"relationship between {specification.get('y')} and {specification.get('x')} (table {source.table_id})",
        "composition": f"{specification.get('aggregation', 'count')} by {specification.get('category')} (table {source.table_id})",
    }
    object_description = object_by_kind.get(kind, source.table_id)
    base = f"Figure {figure_id} | {title}. Study object: {object_description}; observation unit: {observation_unit}; {n} of {denominator} post-filter rows are shown. Mutually exclusive exclusions (missing evaluated first): {excluded} rows with missing figure-required fields; {excluded_nonfinite} rows with non-finite numeric required fields. Exclusions apply only to this figure."
    fully_excluded = accounting.get("groups_fully_excluded", [])
    if fully_excluded:
        base += " Groups with no finite complete observations and therefore no plotted series: " + ", ".join(str(value) for value in fully_excluded) + "."
    if kind == "comparison":
        duplicate_text = "exact duplicates explicitly removed before figure-specific complete-case handling" if facts.get("duplicate_policy") == "drop_exact" else "duplicate rows retained"
        mark_text = "Bars encode group means from a zero baseline; raw distributions remain available in the cleaned data" if facts.get("mark") == "bar" else "Small points are individual observations and large marks are group means; deterministic horizontal jitter only separates points and encodes no value"
        detail = f"{mark_text}. {interval_definition_text(facts['error'])} Intervals and group n come from the same saved group statistics; n=1 groups have no SD/SE/CI. The {facts['groups']} groups in {specification['group']} are unordered categories; {duplicate_text}."
        inference = facts["inference"]
        if inference.get("performed"):
            contrasts = [test for test in inference["tests"] if isinstance(test.get("contrast"), list)]
            p_text = "; ".join(f"{test['contrast'][0]} vs {test['contrast'][1]}: {test['test']}, Holm-adjusted p={test['p_adjusted']:.4g}" for test in contrasts[:6])
            detail += f" Significance was requested and computed on observation unit={inference['observation_unit']} with {inference['design']} design; family={inference['family_size']} pairwise contrasts. {p_text}. Exact adjusted p values are used; stars are added only if requested, with *=p<0.05, **=p<0.01, ***=p<0.001, ns otherwise."
        else:
            detail += " " + inference["reason"]
    elif kind == "time":
        if facts["aggregated"]:
            detail = f"Lines connect explicit means in chronological order; markers identify the same series by color, shape and line style. Independent replicate unit={facts.get('observation_unit')}; repeat structure={facts.get('repeat_structure')}. "
            detail += interval_definition_text(facts["error"])
        elif facts.get("degraded_repeats"):
            detail = f"Repeated time/group keys are shown as unaggregated raw points without connecting lines or error bars; requested aggregation={facts.get('aggregation_requested')}. Independent replicate semantics were not established, so no mean or uncertainty interval was computed."
        else:
            detail = "Lines connect chronologically ordered observations without aggregation; markers identify the same series by color, shape and line style. No interval is computed for unaggregated observations."
        if facts.get("line_gaps"):
            detail += f" Lines are interrupted at {len(facts['line_gaps'])} time/group gaps with no finite complete observation; no interpolation connects across those gaps."
        detail += f" Series={facts['groups']}."
    elif kind == "distribution":
        detail = "Individual observations are shown with deterministic vertical jitter because at least one group has n<5." if facts["small_sample"] else "Bars are histogram counts from zero; bins and all source-row memberships are saved in plot-data. The mean is not substituted for the distribution."
        detail += f" Groups={facts['groups']}. No significance test performed."
    elif kind == "correlation":
        detail = "Points are complete paired observations without aggregation; no fitted line is added unless separately specified."
        statistic = facts["statistic"]
        if statistic.get("computed"):
            ci = f", Fisher-z 95% CI {statistic['ci95'][0]:.4g} to {statistic['ci95'][1]:.4g}" if statistic.get("ci95") else ", CI not computed"
            symbol = "ρ" if statistic.get("method", "").startswith("Spearman") else "r"
            detail += f" {statistic['method']} {symbol}={statistic['estimate']:.4g}{ci}, n={statistic['n']}. The coefficient is descriptive; no significance symbol is drawn."
        elif statistic.get("requested"):
            detail += " Correlation coefficient not computed: " + statistic["reason"]
        else:
            detail += " No correlation coefficient or significance test requested."
        if facts.get("color_scale"):
            scale = facts["color_scale"]
            detail += f" Continuous color encodes {scale['column']} over [{scale['vmin']:.4g}, {scale['vmax']:.4g}] with low-to-high viridis."
    else:
        detail = f"Horizontal bars encode {facts['aggregation']} from a zero baseline for {facts['groups']} unordered categories; bar labels and percentages, where present, derive from the same plot-data."
        if facts.get("remainder_combined"):
            detail += " Categories beyond the 19 largest are explicitly combined into Other; no rows were discarded and constituent source rows are retained."
        detail += " No pie chart or significance test used."
    x_axis_label = build.mapping.get("x", {}).get("label")
    y_axis_label = build.mapping.get("y", {}).get("label")
    if x_axis_label or y_axis_label:
        detail += f" Axis labels: X={x_axis_label or 'not applicable'}; Y={y_axis_label or 'not applicable'}."
    unit_limits = "Axis labels state 'unit not reported' where neither the column name nor case data dictionary supplied a unit."
    limitations = "Missing and non-finite exclusions are figure-specific and use the denominator above; IQR outliers and exact duplicates are reported and retained unless an explicit change record says otherwise. " + unit_limits
    if build.uncertainties:
        limitations += " Unmet request: " + " ".join(build.uncertainties)
    formats = ", ".join(record["format"].upper() for record in exports) or "no successful export"
    return "\n\n".join([base, detail, source_phrase, f"Exports: {formats}. Limitations: {limitations}"])


def relative_plot_records(build: BuildResult, output: Path, figure_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    csv_path = output / "plot-data" / f"{figure_id}.csv"
    json_path = output / "plot-data" / f"{figure_id}.mapping.json"
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    build.plot_data.to_csv(csv_path, index=False)
    plot_record = {"csv": str(csv_path.relative_to(output)), "sha256": sha256_file(csv_path), "rows": int(len(build.plot_data)), "columns": list(build.plot_data.columns), "mapping_json": str(json_path.relative_to(output)), "auxiliary": []}
    mapping_record = dict(build.mapping)
    mapping_record["plot_data_csv"] = str(csv_path.relative_to(output))
    mapping_record["plot_data_sha256"] = sha256_file(csv_path)
    for name, frame in build.auxiliary_data.items():
        auxiliary_path = output / "plot-data" / f"{figure_id}.{safe_name(name)}.csv"
        frame.to_csv(auxiliary_path, index=False)
        record = {"name": name, "path": str(auxiliary_path.relative_to(output)), "sha256": sha256_file(auxiliary_path), "rows": int(len(frame)), "columns": list(frame.columns)}
        plot_record["auxiliary"].append(record)
    mapping_record["auxiliary_plot_data"] = plot_record["auxiliary"]
    return plot_record, mapping_record


def evaluate_task_coverage(requirements: list[dict[str, Any]], figures: list[dict[str, Any]]) -> dict[str, Any]:
    """Compare the independent task.md denominator with the figure registry."""
    records: list[dict[str, Any]] = []
    for requirement in requirements:
        requirement_id = requirement.get("requirement_id")
        record = {
            "requirement_id": requirement_id,
            "type": requirement.get("type"),
            "evidence": requirement.get("evidence"),
            "source": requirement.get("source"),
            "variables": requirement.get("variables"),
        }
        if requirement.get("status") == "unresolved":
            record.update({"status": "unresolved", "figure_id": None, "reasons": requirement.get("unresolved_reasons", [])})
        else:
            figure = next((item for item in figures if item.get("requirement_id") == requirement_id), None)
            if figure is None:
                figure = next((item for item in figures if item.get("id") == requirement.get("figure_id")), None)
            if figure is None:
                record.update({"status": "missing", "figure_id": requirement.get("figure_id"), "reasons": ["No corresponding figure appears in the result registry."]})
            else:
                record["figure_id"] = figure.get("id")
                record["figure_status"] = figure.get("status")
                if figure.get("status") == "complete":
                    record["status"] = "fulfilled"
                elif figure.get("status") == "partial" or figure.get("exports"):
                    record["status"] = "partial"
                    record["reasons"] = [figure.get("error") or "A real figure exists, but inference, export, visual, or statistical requirements remain unmet."]
                else:
                    record["status"] = "failed"
                    record["reasons"] = [figure.get("error", "Figure generation failed.")]
        records.append(record)
    counts = {status: sum(record["status"] == status for record in records) for status in ("fulfilled", "partial", "missing", "unresolved", "failed")}
    summary = {"required": len(records), **counts, "complete": len(records) > 0 and counts["fulfilled"] == len(records)}
    return {"requirements": records, "summary": summary, "denominator_source": "task.md requirement registry, not the generated figure list"}


def initial_uncertainties(inspection: dict[str, Any], case: dict[str, Any]) -> list[str]:
    uncertainties: list[str] = []
    for profile in inspection["profiles"]:
        for column in profile["columns"]:
            if column["inferred_type"] == "numeric" and column["unit"] is None:
                uncertainties.append(f"Unit not reported for {profile['table_id']}.{column['name']}; axis will state this explicitly.")
            if column.get("nonfinite", 0):
                uncertainties.append(f"{profile['table_id']}.{column['name']} has {column['nonfinite']} non-finite numeric values; finite profiles/statistics exclude them, original source values remain in snapshots, and figure exclusions retain source rows.")
        if profile["exact_duplicate_rows_beyond_first"]:
            uncertainties.append(f"{profile['table_id']} has {profile['exact_duplicate_rows_beyond_first']} exact duplicate rows beyond first; retained without averaging.")
        if profile["rows"] == 0:
            uncertainties.append(f"{profile['table_id']} returned zero rows; no empty plot substituted.")
    for source in inspection["source_load_failures"]:
        uncertainties.append(f"Source load failed: {source['path']}: {source.get('error')}")
    if not case.get("case_id") and not case.get("id"):
        uncertainties.append("case_id missing from case.json; null is retained.")
    return uncertainties


def build_result(case: dict[str, Any], context: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    contract = case.get("output_contract", {})
    projection_context = dict(context)
    for name, value in case.items():
        projection_context.setdefault(name, value)
    projected, missing, required_missing = project_output_contract(contract, projection_context)
    closed = output_contract_closed(contract)
    if required_missing:
        context["status"] = "partial"
        if isinstance(projected, dict) and "status" in projected:
            projected["status"] = "partial"
    if closed:
        # A closed contract is constructed directly from its projection. Never
        # merge the full working context back into it after projection.
        result = projected if isinstance(projected, dict) else {}
    else:
        result = dict(context)
        if isinstance(projected, dict):
            result.update(projected)
        elif contract:
            result["contract_result"] = projected
        result["case_id"] = context.get("case_id")
        result["status"] = context["status"]
        result["sources"] = context["sources"]
        result["uncertainty"] = list(dict.fromkeys(
            context["uncertainty"]
            + [f"Unpopulated output_contract field: {field}" for field in missing]
            + [f"Required output_contract field is unpopulated; status forced partial: {field}" for field in required_missing]
        ))
        result["change_records"] = context["change_records"]
    report = {
        "closed": closed,
        "unpopulated_fields": missing,
        "required_missing": required_missing,
        "status_forced_partial": bool(required_missing),
        "run_started_unix": context.get("checks", {}).get("run_started_unix"),
        "projection_policy": "declared fields only at every closed object; no post-projection context merge",
    }
    return result, report


def write_result_checkpoint(result_path: Path, output: Path, case: dict[str, Any], context: dict[str, Any]) -> None:
    result, contract_report = build_result(case, context)
    write_json(output / "quality" / "contract-validation.json", contract_report)
    write_json(result_path, result)


def run_workflow(args: argparse.Namespace) -> int:
    run_started = time.time()
    run_id = uuid.uuid4().hex
    input_dir, work, output = Path(args.input).resolve(), Path(args.work).resolve(), Path(args.output).resolve()
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    inspected = inspect_inputs(input_dir, work)
    case, task_text = inspected["case"], inspected["task_text"]
    specification = read_json(Path(args.spec)) if args.spec else inspected["specification"]
    settings = contract_render_settings(case.get("output_contract", {}))
    figures_spec = specification.get("figures", [])
    requirements = inspected["inspection"].get("task_requirements", [])
    unresolved_requirements = [item for item in requirements if item.get("status") == "unresolved"]
    max_figures = min(int(specification.get("max_figures", 6)), int(args.max_figures))
    bounded_figures = figures_spec[:max_figures]
    write_json(work / "plot-spec.resolved.json", specification)
    write_json(output / "run-spec.json", specification)
    quality_dir = output / "quality"
    write_json(quality_dir / "inspection.json", inspected["inspection"])
    write_json(quality_dir / "task-requirements.json", {"source": "task.md", "requirements": requirements, "denominator_independent_of_generated_figures": True})
    cleaned_records: list[dict[str, Any]] = []
    for table_id, frame in inspected["cleaned"].items():
        clean_path = output / "data" / f"cleaned_{safe_name(table_id)}.csv"
        clean_path.parent.mkdir(parents=True, exist_ok=True)
        frame.to_csv(clean_path, index=False)
        cleaned_records.append({"table_id": table_id, "path": str(clean_path.relative_to(output)), "sha256": sha256_file(clean_path), "raw_sha256": next(profile["raw_sha256"] for profile in inspected["profiles"] if profile["table_id"] == table_id), "cleaned_sha256": dataframe_hash(frame)})
    sources = [{"kind": "case", "path": str(input_dir / "case.json"), "sha256": inspected["inspection"]["case_sha256"]}, {"kind": "task", "path": str(input_dir / "task.md"), "sha256": inspected["inspection"]["task_sha256"]}] + inspected["sources"]
    context: dict[str, Any] = {
        "case_id": case.get("case_id", case.get("id")), "status": "partial", "sources": sources,
        "uncertainty": initial_uncertainties(inspected["inspection"], case) + ["Rendering has not completed; this is an early partial checkpoint."],
        "change_records": inspected["conversions"], "profiles": inspected["profiles"], "cleaned_data": cleaned_records,
        "figures": [], "captions": [], "plot_data": [], "statistics": {}, "checks": {"run_id": run_id, "run_started_unix": run_started, "figures": {}, "source_load_failures": inspected["inspection"]["source_load_failures"]},
        "task_requirements": requirements, "task_coverage": evaluate_task_coverage(requirements, []),
        "environment": environment_record(), "run": {"run_id": run_id, "input": str(input_dir), "work": str(work), "seed": int(specification.get("seed", 20261214)), "max_figures": max_figures},
    }
    if unresolved_requirements:
        for requirement in unresolved_requirements:
            context["uncertainty"].append(f"{requirement['requirement_id']} ({requirement['type']}) unresolved from task.md: " + " ".join(requirement.get("unresolved_reasons", [])))
    if len(figures_spec) > len(bounded_figures):
        context["uncertainty"].append(f"Only first {len(bounded_figures)} of {len(figures_spec)} requested figures attempted within the configured bound.")
    if not inspected["tables"]:
        context["uncertainty"].append("No readable table or SQLite query result discovered.")
    if not bounded_figures:
        context["uncertainty"].append("No figure specification could be inferred or was supplied.")
    result_path = output / "result.json"
    write_json(quality_dir / "task-coverage.json", context["task_coverage"])
    write_result_checkpoint(result_path, output, case, context)
    write_caption_index(output, [])
    code_dir = output / "code"
    code_dir.mkdir(parents=True, exist_ok=True)
    for module in (Path(__file__), Path(__file__).with_name("sciviz.py")):
        shutil.copy2(module, code_dir / module.name)
    (output / "reproduce.sh").write_text("#!/usr/bin/env bash\nset -euo pipefail\npython3 \"$(dirname \"$0\")/code/visualize.py\" run --input \"${1:-/input}\" --work \"${2:-/app/work-rerun}\" --output \"${3:-/app/output-rerun}\" --spec \"$(dirname \"$0\")/run-spec.json\"\n", encoding="utf-8")
    any_export = False
    any_failure = len(figures_spec) > len(bounded_figures) or bool(unresolved_requirements)
    captions: list[str] = []
    for index, figure_spec in enumerate(bounded_figures):
        figure_id = safe_name(str(figure_spec.get("id") or f"figure_{index + 1}"))
        figure_spec = {**figure_spec, **settings}
        figure_spec["id"] = figure_id
        figure_spec.setdefault("dpi", 300)
        figure_spec.setdefault("formats", ["png", "svg"])
        if figure_spec.get("dpi", 300) < 300 and not figure_spec.get("allow_low_dpi", False):
            context["change_records"].append({"figure": figure_id, "action": "raise_dpi", "from": figure_spec["dpi"], "to": 300, "reason": "Formal raster output defaults to at least 300 dpi; low DPI requires explicit preview-only opt-in."})
            figure_spec["dpi"] = 300
        try:
            table_id = figure_spec.get("source")
            if table_id not in inspected["cleaned"]:
                raise DataError(f"Figure source {table_id!r} not found; available={list(inspected['cleaned'])}")
            table = inspected["tables"][table_id]
            frame = inspected["cleaned"][table_id].copy()
            if figure_spec.get("duplicate_policy", "retain") == "drop_exact":
                columns = [column for column in frame.columns if column not in INTERNAL_COLUMNS]
                before = len(frame)
                frame = frame.loc[~frame[columns].duplicated(keep="first")].copy()
                context["change_records"].append({"figure": figure_id, "action": "drop_exact_duplicates", "affected_rows": before - len(frame), "reason": "Explicitly requested in resolved specification; no duplicate averaging."})
            elif figure_spec.get("duplicate_policy", "retain") != "retain":
                raise DataError("duplicate_policy must be 'retain' or explicit 'drop_exact'.")
            frame, filter_records = apply_filters(frame, figure_spec.get("filters"))
            check_log_request(frame, figure_spec)
            kind = figure_spec.get("type")
            if kind not in BUILDERS:
                raise DataError(f"Unsupported figure type {kind!r}; choose {sorted(BUILDERS)}")
            build = BUILDERS[kind](frame, figure_spec, inspected["units"])
            context["change_records"].extend(filter_records)
            context["change_records"].extend(build.extra_changes)
            context["uncertainty"].extend(build.uncertainties)
            plot_record, mapping_record = relative_plot_records(build, output, figure_id)
            source_record = next(source for source in inspected["sources"] if Path(source["path"]) == table.source_path)
            mapping_record.update({"figure_id": figure_id, "figure_type": kind, "source": {"table_id": table_id, "path": str(table.source_path), "sha256": source_record["sha256"], "query": table.query}, "filters": filter_records, "cleaning": {"duplicate_policy": figure_spec.get("duplicate_policy", "retain"), "outlier_policy": "IQR outliers reported and retained", "missing_policy": "figure-specific complete cases with finite numeric values; missing and non-finite exclusions counted separately"}, "render_specification": figure_spec, "plot_data_sha256_computed_from_csv": sha256_file(output / plot_record["csv"])})
            # The mapping path is defined by the plot record, not by a second handwritten number source.
            mapping_path = output / plot_record["mapping_json"]
            write_json(mapping_path, mapping_record)
            plot_record["sha256"] = sha256_file(output / plot_record["csv"])
            context["plot_data"].append(plot_record)
            context["statistics"][figure_id] = build.mapping.get("statistics")
            context["checks"]["figures"][figure_id] = {"observation_accounting": build.mapping["observation_accounting"]}
            exports, visual, export_errors = export_figure(build, figure_id, figure_spec, work, output, run_started)
            plt.close(build.figure)
            caption = caption_text(figure_id, figure_spec, build, table, source_record["sha256"], exports)
            caption_path = output / "captions" / f"{figure_id}.md"
            caption_path.parent.mkdir(parents=True, exist_ok=True)
            caption_path.write_text(caption + "\n", encoding="utf-8")
            captions.append(caption)
            figure_status = "complete" if exports and not export_errors and not visual["tick_overlap_candidates"] and not visual["legend_data_overlap_candidates"] and not build.uncertainties else "partial"
            if export_errors or build.uncertainties:
                any_failure = True
            if visual["tick_overlap_candidates"] or visual["legend_data_overlap_candidates"]:
                any_failure = True
            if visual["tick_overlap_candidates"]:
                context["uncertainty"].append(f"{figure_id}: automatic tick-overlap candidates require visual review: {visual['tick_overlap_candidates'][:3]}")
            if visual["legend_data_overlap_candidates"]:
                context["uncertainty"].append(f"{figure_id}: legend/data overlap candidates require layout correction and visual review: {visual['legend_data_overlap_candidates'][:3]}")
            if exports:
                any_export = True
            figure_record = {"id": figure_id, "requirement_id": figure_spec.get("requirement_id"), "type": kind, "source": table_id, "status": figure_status, "reason": figure_spec.get("title", "Schema- and task-driven encoding"), "exports": exports, "caption": str(caption_path.relative_to(output)), "plot_data": plot_record["csv"], "mapping": plot_record["mapping_json"], "export_errors": export_errors}
            context["figures"].append(figure_record)
            context["captions"].append({"figure_id": figure_id, "path": str(caption_path.relative_to(output)), "text": caption})
            context["checks"]["figures"][figure_id] = {"visual": visual, "exports": exports, "observation_accounting": build.mapping["observation_accounting"], "encoding_errors": visual["encoding_errors"], "bar_baseline_errors": visual["bar_baseline_errors"]}
        except Exception as exc:
            any_failure = True
            context["figures"].append({"id": figure_id, "requirement_id": figure_spec.get("requirement_id"), "type": figure_spec.get("type"), "source": figure_spec.get("source"), "status": "failed", "error": f"{type(exc).__name__}: {exc}", "exports": []})
            context["uncertainty"].append(f"{figure_id} failed: {type(exc).__name__}: {exc}")
            context["checks"]["figures"][figure_id] = {"error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc(limit=5)}
        context["task_coverage"] = evaluate_task_coverage(requirements, context["figures"])
        context["checks"]["task_coverage"] = context["task_coverage"]["summary"]
        write_json(quality_dir / "task-coverage.json", context["task_coverage"])
        coverage_pending = bool(requirements) and not context["task_coverage"]["summary"]["complete"]
        context["status"] = "partial" if any_failure or not any_export or coverage_pending else "complete"
        context["uncertainty"] = [item for item in context["uncertainty"] if item != "Rendering has not completed; this is an early partial checkpoint."]
        if not any_export and not any_failure and not bounded_figures:
            context["status"] = "no_data" if not inspected["tables"] or all(profile["rows"] == 0 for profile in inspected["profiles"]) else "partial"
        write_caption_index(output, context["captions"])
        write_result_checkpoint(result_path, output, case, context)
    context["task_coverage"] = evaluate_task_coverage(requirements, context["figures"])
    context["checks"]["task_coverage"] = context["task_coverage"]["summary"]
    write_json(quality_dir / "task-coverage.json", context["task_coverage"])
    coverage_pending = bool(requirements) and not context["task_coverage"]["summary"]["complete"]
    if not bounded_figures:
        context["status"] = "no_data" if not inspected["tables"] or all(profile["rows"] == 0 for profile in inspected["profiles"]) else "partial"
    elif not any_export:
        context["status"] = "partial"
    elif not any_failure and not coverage_pending and len(context["figures"]) == len(figures_spec) and all(figure["status"] == "complete" for figure in context["figures"]):
        context["status"] = "complete"
    else:
        context["status"] = "partial"
    context["checks"]["run_finished_unix"] = time.time()
    context["checks"]["elapsed_seconds"] = context["checks"]["run_finished_unix"] - run_started
    write_caption_index(output, context["captions"])
    write_result_checkpoint(result_path, output, case, context)
    print(json.dumps({"status": context["status"], "figures": len(context["figures"]), "exports": sum(len(figure.get("exports", [])) for figure in context["figures"]), "result": str(result_path), "elapsed_seconds": context["checks"]["elapsed_seconds"]}, ensure_ascii=False))
    return 0 if context["status"] == "complete" else 2


def compare_statistical_tables(actual: pd.DataFrame, expected: pd.DataFrame, label: str) -> list[str]:
    errors: list[str] = []
    if len(actual) != len(expected):
        return [f"{label}: row count {len(actual)} != {len(expected)}"]
    candidates = ["n", "mean", "sd", "se", "ci95_low", "ci95_high", "error_low", "error_high", "median", "min", "max", "value", "percent_of_valid_rows", "source_rows"]
    columns = [column for column in candidates if column in actual.columns and column in expected.columns]
    for column in columns:
        for index in range(len(actual)):
            left, right = actual.iloc[index][column], expected.iloc[index][column]
            if pd.isna(left) and pd.isna(right):
                continue
            try:
                equal = math.isclose(float(left), float(right), rel_tol=1e-9, abs_tol=1e-9)
            except (TypeError, ValueError):
                equal = str(left) == str(right)
            if not equal:
                errors.append(f"{label}: row {index + 1} column {column}: {left!r} != {right!r}")
    return errors


def verify_comparison_statistics(output: Path, figure_id: str, mapping: dict[str, Any], plot_data: pd.DataFrame) -> list[str]:
    errors: list[str] = []
    mapped = pd.DataFrame(mapping["statistics"])
    errors.extend(compare_statistical_tables(mapped, plot_data, f"{figure_id} mapping versus plot-data"))
    source_id = mapping.get("source", {}).get("table_id", "")
    cleaned_path = output / "data" / f"cleaned_{safe_name(source_id)}.csv"
    if not cleaned_path.is_file():
        return errors + [f"{figure_id}: cleaned source snapshot missing for independent statistical verification"]
    try:
        frame = pd.read_csv(cleaned_path)
        specification = mapping["render_specification"]
        if specification.get("duplicate_policy", "retain") == "drop_exact":
            columns = [column for column in frame.columns if column not in INTERNAL_COLUMNS]
            frame = frame.loc[~frame[columns].duplicated(keep="first")].copy()
        filter_specs = [record.get("filter", record) for record in mapping.get("filters", [])]
        frame, _ = apply_filters(frame, filter_specs)
        valid, _ = complete_cases(frame, [specification["group"], specification["value"]])
        expected = group_statistics(valid, specification["group"], specification["value"], mapping["error_interval"]["definition"])
        errors.extend(compare_statistical_tables(mapped, expected, f"{figure_id} mapping versus cleaned-data recomputation"))
        observation_record = next((item for item in mapping.get("auxiliary_plot_data", []) if item.get("name") == "observations"), None)
        if specification.get("mark", "point") == "point":
            if observation_record is None:
                errors.append(f"{figure_id}: raw observations plot-data missing for point comparison")
            else:
                observations = pd.read_csv(output / observation_record["path"])
                if len(observations) != len(valid):
                    errors.append(f"{figure_id}: raw observations count {len(observations)} != cleaned valid count {len(valid)}")
                if sorted(observations["source_row"].astype(int).tolist()) != sorted(valid[ROW_ID].astype(int).tolist()):
                    errors.append(f"{figure_id}: raw observation source rows differ from cleaned valid rows")
                expected_values = valid.set_index(ROW_ID)[specification["value"]].astype(float).to_dict()
                for observation in observations.itertuples(index=False):
                    expected_value = expected_values.get(int(observation.source_row))
                    if expected_value is None or not math.isclose(float(observation.y_value), float(expected_value), rel_tol=1e-9, abs_tol=1e-9):
                        errors.append(f"{figure_id}: raw observation y mismatch at source row {observation.source_row}")
    except Exception as exc:
        errors.append(f"{figure_id}: statistical recomputation failed: {type(exc).__name__}: {exc}")
    return errors


def result_figure_records(result: dict[str, Any]) -> list[dict[str, Any]]:
    if isinstance(result.get("figures"), list):
        return result["figures"]

    def search(node: Any) -> list[dict[str, Any]]:
        if isinstance(node, dict):
            for key, value in node.items():
                normalized = re.sub(r"[^a-z0-9]", "", str(key).lower())
                if normalized in {"figures", "plots", "charts"} and isinstance(value, list):
                    return value
            for value in node.values():
                found = search(value)
                if found:
                    return found
        elif isinstance(node, list):
            for value in node:
                found = search(value)
                if found:
                    return found
        return []

    return search(result)


def verify_output(output: Path) -> dict[str, Any]:
    result_path = output / "result.json"
    errors: list[str] = []
    checks = 0
    if not result_path.is_file():
        return {"valid": False, "errors": ["result.json missing"], "checks": 0}
    result = read_json(result_path)
    for path in nonfinite_json_paths(result):
        errors.append(f"result.json contains a nonfinite number at {path}")
    inspection_path = output / "quality" / "inspection.json"
    inspection = read_json(inspection_path) if inspection_path.is_file() else {}
    contract = inspection.get("output_contract", {}) if isinstance(inspection, dict) else {}
    closed = output_contract_closed(contract)
    core_fields = ("case_id", "status") if closed else ("case_id", "status", "sources", "uncertainty", "change_records")
    for field_name in core_fields:
        checks += 1
        if field_name not in result:
            errors.append(f"Missing required field {field_name}")
    contract_required_missing: list[str] = []
    if contract:
        contract_errors, contract_required_missing = validate_output_contract(result, contract)
        errors.extend(contract_errors)
        checks += 1
    contract_report_path = output / "quality" / "contract-validation.json"
    contract_report = read_json(contract_report_path) if contract_report_path.is_file() else {}
    if closed and not contract_report_path.is_file():
        errors.append("Closed output contract validation sidecar is missing")
    if contract_report:
        for path in nonfinite_json_paths(contract_report):
            errors.append(f"contract-validation.json contains a nonfinite number at {path}")
        if contract_report.get("required_missing", []) != contract_required_missing:
            errors.append("Required-field sidecar differs from recursive contract verification")
        if contract_required_missing and result.get("status") == "complete":
            errors.append("Required contract fields are unpopulated but status is complete")
    run_started = float(result.get("checks", {}).get("run_started_unix", contract_report.get("run_started_unix") or 0))
    figure_records = result_figure_records(result)
    requirements = inspection.get("task_requirements", []) if isinstance(inspection, dict) else []
    recomputed_coverage = evaluate_task_coverage(requirements, figure_records)
    coverage_path = output / "quality" / "task-coverage.json"
    saved_coverage = read_json(coverage_path) if coverage_path.is_file() else None
    coverage = recomputed_coverage
    if saved_coverage is not None:
        for path in nonfinite_json_paths(saved_coverage):
            errors.append(f"task-coverage.json contains a nonfinite number at {path}")
        if closed and not figure_records:
            # A closed contract may legally omit the public figure registry. The
            # internal registry remains the numerator; verify its artifacts.
            coverage = saved_coverage
            expected_ids = [item.get("requirement_id") for item in requirements]
            saved_ids = [item.get("requirement_id") for item in saved_coverage.get("requirements", [])]
            if saved_ids != expected_ids:
                errors.append("Internal task coverage requirement IDs differ from task.md registry")
            for item in saved_coverage.get("requirements", []):
                if item.get("status") == "fulfilled":
                    figure_id = safe_name(str(item.get("figure_id")))
                    if not (output / "figures" / f"{figure_id}.png").is_file() or not (output / "plot-data" / f"{figure_id}.mapping.json").is_file():
                        errors.append(f"{item.get('requirement_id')}: fulfilled internal coverage lacks PNG/mapping artifacts")
        elif saved_coverage.get("summary") != recomputed_coverage["summary"]:
            errors.append("Task coverage sidecar differs from task.md requirements and figure registry")
    elif requirements:
        errors.append("Task coverage sidecar is missing")
    if requirements and result.get("status") == "complete" and not coverage.get("summary", {}).get("complete"):
        errors.append("Task requirement denominator is not fulfilled; complete status is invalid")
    for figure in figure_records:
        figure_id = figure.get("id")
        accounting = result.get("checks", {}).get("figures", {}).get(figure_id, {}).get("observation_accounting")
        if accounting:
            checks += 1
            if accounting["rows_after_filter"] != accounting["plotted_rows"] + accounting["excluded_missing_rows"] + accounting.get("excluded_nonfinite_rows", 0):
                errors.append(f"{figure_id}: observation accounting mismatch")
        for export in figure.get("exports", []):
            path = output / export["path"]
            checks += 1
            if not path.is_file():
                errors.append(f"{figure_id}: missing {export['path']}")
                continue
            if sha256_file(path) != export["sha256"]:
                errors.append(f"{figure_id}: hash mismatch for {export['path']}")
            if run_started and path.stat().st_mtime < run_started - 1:
                errors.append(f"{figure_id}: stale file registered for {export['path']}")
            if export["format"] == "png":
                try:
                    validate_png(path, export["checks"].get("expected_width_px", export["checks"]["width_px"]), export["checks"].get("expected_height_px", export["checks"]["height_px"]), int(round(export["checks"]["dpi_x"])))
                except Exception as exc:
                    errors.append(f"{figure_id}: PNG verification failed: {exc}")
        caption_path = figure.get("caption")
        if caption_path:
            checks += 1
            caption = output / caption_path
            if not caption.is_file() or len(caption.read_text(encoding="utf-8").strip()) < 100:
                errors.append(f"{figure_id}: caption missing or not independently informative")
        mapping_path = figure.get("mapping")
        if mapping_path:
            checks += 1
            mapping = read_json(output / mapping_path)
            for path in nonfinite_json_paths(mapping):
                errors.append(f"{figure_id}: mapping contains a nonfinite number at {path}")
            mapped_accounting = mapping.get("observation_accounting")
            if mapped_accounting:
                checks += 1
                if mapped_accounting["rows_after_filter"] != mapped_accounting["plotted_rows"] + mapped_accounting["excluded_missing_rows"] + mapped_accounting.get("excluded_nonfinite_rows", 0):
                    errors.append(f"{figure_id}: mapping observation accounting mismatch")
                if accounting is not None and accounting != mapped_accounting:
                    errors.append(f"{figure_id}: result and mapping observation accounting differ")
                accounting = mapped_accounting
            csv_path = output / mapping["plot_data_csv"]
            for auxiliary in mapping.get("auxiliary_plot_data", []):
                auxiliary_path = output / auxiliary["path"]
                checks += 1
                if not auxiliary_path.is_file() or sha256_file(auxiliary_path) != auxiliary["sha256"]:
                    errors.append(f"{figure_id}: auxiliary plot-data hash mismatch for {auxiliary['name']}")
            if not csv_path.is_file() or sha256_file(csv_path) != mapping["plot_data_sha256"]:
                errors.append(f"{figure_id}: plot-data hash mismatch")
            elif figure.get("type") == "comparison":
                errors.extend(verify_comparison_statistics(output, figure_id, mapping, pd.read_csv(csv_path)))
            elif figure.get("type") in {"time", "composition"} and isinstance(mapping.get("statistics"), list):
                errors.extend(compare_statistical_tables(pd.DataFrame(mapping["statistics"]), pd.read_csv(csv_path), f"{figure_id} mapping versus plot-data"))
            if figure.get("type") == "time":
                aggregated = str(mapping.get("aggregation", "")).startswith("explicit mean")
                requested_aggregation = mapping.get("render_specification", {}).get("aggregation", "none")
                if aggregated and (requested_aggregation != "mean" or not mapping.get("error_interval", {}).get("independent_replicate_unit")):
                    errors.append(f"{figure_id}: repeated-time mean lacks explicit mean aggregation or independent replicate semantics")
                if not aggregated and any(int(row.get("n", 0)) != 1 for row in mapping.get("statistics", [])):
                    errors.append(f"{figure_id}: unaggregated time mapping contains an implicit multi-row mean")
            if "statistics" in result and json.dumps(json_safe(result.get("statistics", {}).get(figure_id)), sort_keys=True, ensure_ascii=False, allow_nan=False) != json.dumps(json_safe(mapping.get("statistics")), sort_keys=True, ensure_ascii=False, allow_nan=False):
                errors.append(f"{figure_id}: result.statistics and mapping statistics differ")
            if accounting and caption_path:
                caption_body = (output / caption_path).read_text(encoding="utf-8")
                required_count = f"{accounting['plotted_rows']} of {accounting['rows_after_filter']} post-filter rows"
                if required_count not in caption_body:
                    errors.append(f"{figure_id}: caption denominator differs from observation accounting")
            if figure.get("type") == "comparison":
                stats = pd.DataFrame(mapping["statistics"])
                for row in stats.itertuples(index=False):
                    if row.n >= 2 and mapping["error_interval"]["definition"].lower() == "sd":
                        if not math.isclose(row.error_high - row.mean, row.sd, rel_tol=1e-8, abs_tol=1e-8):
                            errors.append(f"{figure_id}: SD error definition mismatch")
                    if row.n >= 2 and mapping["error_interval"]["definition"].lower() == "se":
                        if not math.isclose(row.error_high - row.mean, row.se, rel_tol=1e-8, abs_tol=1e-8):
                            errors.append(f"{figure_id}: SE error definition mismatch")
    return {"valid": not errors and result.get("status") == "complete", "status": result.get("status"), "errors": errors, "checks": checks, "figures": len(figure_records)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    subparsers = parser.add_subparsers(dest="command", required=True)
    inspect_parser = subparsers.add_parser("inspect", help="Discover actual inputs and write compact profiles plus a candidate spec.")
    inspect_parser.add_argument("--input", default="/input")
    inspect_parser.add_argument("--work", default="/app/work")
    run_parser = subparsers.add_parser("run", help="Audit, compute, plot, caption, export, and write result.json.")
    run_parser.add_argument("--input", default="/input")
    run_parser.add_argument("--work", default="/app/work")
    run_parser.add_argument("--output", default="/app/output")
    run_parser.add_argument("--spec", help="Optional confirmed plot-spec JSON; default is the schema-derived candidate.")
    run_parser.add_argument("--max-figures", type=int, default=6, help="Hard rendering bound (default: 6).")
    verify_parser = subparsers.add_parser("verify", help="Verify current hashes, freshness, exports, accounting, captions and error definitions.")
    verify_parser.add_argument("--output", default="/app/output")
    args = parser.parse_args(argv)
    try:
        if args.command == "inspect":
            result = inspect_inputs(Path(args.input).resolve(), Path(args.work).resolve())
            print(json.dumps({"tables": len(result["tables"]), "figures_proposed": len(result["specification"]["figures"]), "inspection": str(Path(args.work).resolve() / "inspection.json")}, ensure_ascii=False))
            return 0
        if args.command == "run":
            return run_workflow(args)
        summary = verify_output(Path(args.output).resolve())
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if summary["valid"] else 2
    except Exception as exc:
        print(json.dumps({"status": "failed", "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
