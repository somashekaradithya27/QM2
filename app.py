"""Client workspace for optimizing, exploring, and comparing delivery routes."""

import csv
from dataclasses import asdict
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path

import plotly.graph_objects as go
from plotly.colors import qualitative
import streamlit as st

from routing import calculate
from solver import BENCHMARK_TIME
from vrp import InputError, Instance, parse_vrp


PALETTE = qualitative.Dark24
ACCENT = "#087d71"
QUICK_TIME = 10.0
CHART_OPTIONS = {"displaylogo": False, "scrollZoom": False}
DEMO = Instance(
    "Example delivery network",
    tuple(range(1, 20)),
    ((50, 50), (14, 28), (26, 20), (17, 41), (35, 26), (28, 37), (38, 15),
     (18, 72), (28, 83), (37, 71), (23, 63), (44, 87), (49, 72),
     (64, 34), (75, 23), (82, 35), (72, 49), (88, 53), (83, 64)),
    (0, 8, 4, 7, 5, 6, 9, 8, 5, 7, 4, 6, 8, 5, 9, 4, 7, 6, 8),
    33,
)


def route_map(instance, summaries, selected):
    points = dict(zip(instance.ids, instance.coordinates))
    demands = dict(zip(instance.ids, instance.demand))
    figure = go.Figure()
    for index, route in enumerate(summaries, 1):
        if selected and index != selected:
            continue
        x, y = zip(*(points[node] for node in route.sequence))
        figure.add_scatter(
            x=x, y=y, mode="lines+markers", name=f"Vehicle {index}",
            line={"color": PALETTE[(index - 1) % len(PALETTE)], "width": 3 if selected else 2},
            marker={"size": 8 if selected else 6},
            customdata=[(node, step, demands[node]) for step, node in enumerate(route.sequence)],
            hovertemplate="Node %{customdata[0]}<br>Stop %{customdata[1]}"
                          "<br>Demand %{customdata[2]}<extra>%{fullData.name}</extra>",
        )
    x, y = points[instance.ids[0]]
    figure.add_scatter(
        x=[x], y=[y], mode="markers", name="Depot",
        marker={"symbol": "diamond", "size": 16, "color": ACCENT,
                "line": {"color": "#ffffff", "width": 2}},
        hovertemplate=f"Depot {instance.ids[0]}<extra></extra>",
    )
    axis = {"showgrid": True, "gridcolor": "#dde9ec", "zeroline": False}
    figure.update_layout(
        height=455, margin={"l": 12, "r": 12, "t": 18, "b": 12},
        xaxis={**axis, "title": "X coordinate"},
        yaxis={**axis, "title": "Y coordinate", "scaleanchor": "x", "scaleratio": 1},
        showlegend=False, paper_bgcolor="#ffffff", plot_bgcolor="#f2f8f9",
        uirevision=f"vehicle-{selected}",
    )
    return figure


def plan_csv(instance, audit, capacity):
    demands = dict(zip(instance.ids, instance.demand))
    content = StringIO()
    writer = csv.writer(content)
    writer.writerow(("vehicle", "visit_order", "node_id", "stop_type", "demand",
                     "route_load", "vehicle_capacity", "route_distance"))
    for number, route in enumerate(audit.routes, 1):
        for order, node in enumerate(route.sequence):
            writer.writerow((number, order, node, "depot" if node == instance.ids[0] else "customer",
                             demands[node], route.load, capacity, route.distance))
    return content.getvalue()


def fleet_metrics(routes, capacity):
    """Summarize capacity using only the audited routes and their assigned loads."""
    served_load = sum(route.load for route in routes)
    available = len(routes) * capacity
    utilization = served_load / available if available else None
    lower_bound = max(1, (served_load + capacity - 1) // capacity) if routes else 0
    return utilization, available - served_load, lower_bound


def utilization_label(utilization):
    return f"{utilization:.1%}" if utilization is not None else "—"


def show_fleet(audit, capacity, selected, mode):
    _, spare, lower_bound = fleet_metrics(audit.routes, capacity)
    total_capacity = len(audit.routes) * capacity
    with st.container(key=f"plan-metrics-{mode}-fleet"):
        load, available, minimum = st.columns(3)
        load.metric("Load assigned", f"{total_capacity - spare:,}")
        available.metric("Total fleet capacity", f"{total_capacity:,}")
        minimum.metric("Capacity lower bound", lower_bound,
                       help="Minimum implied by total demand and vehicle capacity. Packing constraints can require more vehicles.")

    if not audit.routes:
        st.info("This plan uses no vehicles.")
        return
    st.subheader("How full is each vehicle?")
    vehicle_ids = list(range(1, len(audit.routes) + 1))
    labels = [f"Vehicle {index}" for index in vehicle_ids]
    colors = [ACCENT if not selected or index == selected else "#a6bdc4" for index in vehicle_ids]
    figure = go.Figure(go.Bar(
        x=vehicle_ids, y=[100 * route.load / capacity for route in audit.routes],
        marker_color=colors, customdata=[(label, route.load, capacity - route.load)
                                        for label, route in zip(labels, audit.routes)],
        hovertemplate="%{customdata[0]}<br>Capacity used %{y:.1f}%"
                      "<br>Load %{customdata[1]}<br>Spare %{customdata[2]}<extra></extra>",
    ))
    figure.update_layout(height=295, margin={"l": 12, "r": 12, "t": 14, "b": 10},
                         xaxis={"title": "Vehicle number", "dtick": max(1, len(vehicle_ids) // 10)},
                         yaxis={"title": "Capacity used", "range": [0, 105], "ticksuffix": "%"},
                         plot_bgcolor="#f2f8f9", paper_bgcolor="#ffffff")
    st.plotly_chart(figure, width="stretch", config=CHART_OPTIONS)


def show_vehicle_stops(instance, route, selected):
    demands = dict(zip(instance.ids, instance.demand))
    depot = instance.ids[0]
    st.markdown(f"**Vehicle {selected} visit sequence**")
    st.dataframe([
        {"Visit order": index, "Node ID": node,
         "Stop": "Depot departure" if index == 0 else "Depot return" if node == depot else "Customer",
         "Demand": demands[node]}
        for index, node in enumerate(route.sequence)
    ], hide_index=True, width="stretch")


def show_plan(instance, result, audit, mode, budget):
    if audit is None:
        st.warning(result.status)
        return

    utilization, spare, _ = fleet_metrics(audit.routes, result.capacity)
    with st.container(key=f"plan-metrics-{mode}"):
        distance, vehicles, capacity_used, reserve = st.columns(4)
        distance.metric("Total distance", f"{audit.distance:,}")
        vehicles.metric("Vehicles used", len(audit.routes))
        capacity_used.metric("Fleet capacity used", utilization_label(utilization),
                             help="Total assigned load divided by total capacity of the vehicles used.")
        reserve.metric("Spare capacity", f"{spare:,}", help="Combined unused capacity in this plan.")
    label = "Quick plan" if budget == QUICK_TIME else "Full benchmark"
    if mode == "scenario":
        label = "Capacity scenario"
    st.html(f'<div class="rq-result-meta"><strong class="rq-verified">Verified</strong>'
            f'<span>{label} · {result.elapsed:.2f} s elapsed · Best at {result.best_at:.2f} s'
            f' · {result.capacity:,} capacity per vehicle</span></div>')

    with st.container(border=True, key=f"route-tools-{mode}"):
        with st.container(key=f"route-actions-{mode}"):
            filters, csv_action, json_action = st.columns([2.4, 1, 1], vertical_alignment="bottom")
        selected = filters.selectbox(
            "Vehicle to inspect", range(len(audit.routes) + 1), key=f"{mode}-route",
            format_func=lambda index: "All vehicles" if index == 0 else f"Vehicle {index}",
        )
        csv_action.download_button(
            "Download CSV", plan_csv(instance, audit, result.capacity),
            file_name=f"{mode}-route-stops.csv", mime="text/csv", key=f"{mode}-csv",
            width="stretch", help="One row per stop, including departure and return to the depot.",
        )
        json_action.download_button(
            "Download JSON", json.dumps({**asdict(result), "feasible": True}, indent=2),
            file_name=f"{mode}-route-plan.json", mime="application/json", key=f"{mode}-json",
            width="stretch",
        )

        routes_tab, fleet_tab, details_tab, progress_tab = st.tabs([
            "Route map", "Fleet overview", "Vehicle details", "Search progress",
        ])
        with routes_tab:
            st.caption("The teal diamond marks the depot. Hover over a stop for its visit order and demand.")
            st.plotly_chart(route_map(instance, audit.routes, selected), width="stretch", config=CHART_OPTIONS)
        with fleet_tab:
            show_fleet(audit, result.capacity, selected, mode)
        with details_tab:
            if audit.routes:
                rows = []
                for number, route in enumerate(audit.routes, 1):
                    if selected and number != selected:
                        continue
                    rows.append(
                        {"Vehicle": number, "Stops": len(route.sequence) - 2, "Distance": route.distance,
                         "Load": route.load, "Utilization": 100 * route.load / result.capacity,
                         "Visit sequence": " → ".join(map(str, route.sequence))}
                    )
                st.dataframe(rows, hide_index=True, width="stretch", column_config={
                    "Utilization": st.column_config.ProgressColumn("Capacity used", min_value=0, max_value=100,
                                                                   format="%.1f%%"),
                    "Visit sequence": st.column_config.TextColumn(width="large"),
                })
                if selected:
                    show_vehicle_stops(instance, audit.routes[selected - 1], selected)
            else:
                st.info("This instance has no customers to visit.")
        with progress_tab:
            times, scores = zip(*result.improvements)
            chart = go.Figure(go.Scatter(
                x=(*times, result.elapsed), y=(*scores, scores[-1]), mode="lines+markers",
                line={"shape": "hv", "color": ACCENT, "width": 3}, name="Best distance",
                hovertemplate="%{x:.3f} s · Distance %{y:,}<extra></extra>",
            ))
            chart.update_layout(xaxis_title="Elapsed optimization time (s)", yaxis_title="Best distance",
                                height=330, margin={"l": 10, "r": 10, "t": 15, "b": 15})
            st.plotly_chart(chart, width="stretch", config=CHART_OPTIONS)
            st.caption(f"Seed {result.seed}. The timer includes search and optimization setup. "
                       "Distance is the sum of individually rounded Euclidean edges.")


def compare(baseline, alternative):
    original, original_audit = baseline
    scenario, scenario_audit = alternative
    if original_audit is None or scenario_audit is None:
        return
    st.subheader("Impact of changing vehicle capacity")
    original_use, original_spare, _ = fleet_metrics(original_audit.routes, original.capacity)
    scenario_use, scenario_spare, _ = fleet_metrics(scenario_audit.routes, scenario.capacity)
    metrics = (
        ("Vehicle capacity", original.capacity, scenario.capacity),
        ("Total distance", original.distance, scenario.distance),
        ("Vehicles used", len(original.routes), len(scenario.routes)),
        ("Spare capacity", original_spare, scenario_spare),
    )
    rows = [
        {"Measure": label, "Original plan": f"{before:,}", "Scenario": f"{after:,}", "Change": f"{after - before:+,}"}
        for label, before, after in metrics
    ]
    use_change = "—"
    if original_use is not None and scenario_use is not None:
        use_change = f"{100 * (scenario_use - original_use):+.1f} pp"
    rows.append({"Measure": "Fleet utilization", "Original plan": utilization_label(original_use),
                 "Scenario": utilization_label(scenario_use), "Change": use_change})
    st.dataframe(rows, hide_index=True, width="stretch")
    st.caption("Each column shows a separately optimized plan. Utilization changes use percentage points (pp).")


def run_plan(instance, mode, budget, capacity=None):
    st.session_state.pop(f"{mode}-route", None)
    with st.spinner("Optimizing routes and checking feasibility…"):
        try:
            st.session_state[mode] = calculate(instance, capacity=capacity, time_limit=budget)
            st.session_state[f"{mode}-limit"] = budget
        except RuntimeError as exc:
            st.session_state.pop(mode, None)
            st.error(str(exc))


def upload_key():
    return f"vrp-file-{st.session_state.get('upload-version', 0)}"


def replace_file():
    st.session_state["upload-version"] = st.session_state.get("upload-version", 0) + 1


def select_input():
    st.html("""
        <header class="rq-header">
            <span class="rq-mark" aria-hidden="true">↗</span>
            <span class="rq-brand">RouteIQ</span>
            <small>Delivery route planner</small>
        </header>
    """)
    with st.container(border=True, key="upload-card"):
        st.header("Upload your routing file")
        return network_picker()


def network_picker():
    upload = st.file_uploader(
        "Choose a .vrp file", type=["vrp"], key=upload_key(),
        help="Select a single-depot CVRP file with EUC_2D distances. The supplied Instance_1.vrp, "
             "Instance_2.vrp, and Instance_3.vrp files are compatible.",
    )
    if upload is not None:
        st.session_state["demo-active"] = False
        st.button("Replace file", on_click=replace_file)
    elif st.session_state.get("demo-active"):
        if st.button("Clear demo", width="stretch"):
            st.session_state["demo-active"] = False
            st.rerun()
    elif st.button("Try demo network"):
        st.session_state["demo-active"] = True
        st.session_state["demo-run-requested"] = True
        st.rerun()
    return upload


def main():
    st.set_page_config(page_title="RouteIQ | Delivery Route Planner", page_icon="🧭", layout="wide")
    st.html(Path(__file__).with_name("dashboard.css"))
    upload = select_input()
    data = upload.getvalue() if upload is not None else None
    demo_enabled = st.session_state.get("demo-active", False)
    fingerprint = "demo" if demo_enabled else sha256(data).hexdigest() if data is not None else None
    if fingerprint != st.session_state.get("file-hash"):
        for key in ("benchmark", "scenario", "benchmark-limit", "scenario-limit",
                    "benchmark-route", "scenario-route", "scenario-capacity"):
            st.session_state.pop(key, None)
        st.session_state["file-hash"] = fingerprint
    if data is None and not demo_enabled:
        return
    try:
        instance = DEMO if demo_enabled else parse_vrp(data)
    except InputError as exc:
        st.error(str(exc))
        return

    st.header(instance.name)
    if demo_enabled:
        st.caption("Demo network · Synthetic delivery data")
    with st.container(key="instance-metrics"):
        customers, capacity, demand = st.columns(3)
        customers.metric("Customers", instance.customer_count)
        capacity.metric("Original vehicle capacity", f"{instance.capacity:,}")
        demand.metric("Total demand", f"{sum(instance.demand):,}")

    benchmark_tab, scenario_tab = st.tabs(["Route plan", "Compare capacity"])
    with benchmark_tab:
        run_demo = st.session_state.pop("demo-run-requested", False)
        with st.container(border=True, key="plan-actions"):
            quick, full = st.columns(2)
            run_quick = quick.button("Quick plan · up to 10 s", key="run-quick", type="primary", width="stretch")
            run_full = full.button("Full benchmark · up to 30 s", key="run-benchmark", width="stretch")
            st.caption("Both use the original capacity and verify every route. The full benchmark gives the search more time.")
        if run_quick or (run_demo and demo_enabled):
            run_plan(instance, "benchmark", QUICK_TIME)
        elif run_full:
            run_plan(instance, "benchmark", BENCHMARK_TIME)
        if "benchmark" in st.session_state:
            show_plan(instance, *st.session_state["benchmark"], "benchmark",
                      st.session_state.get("benchmark-limit", BENCHMARK_TIME))

    with scenario_tab:
        st.write("Change vehicle capacity to see the effect on distance and vehicles used.")
        budget = st.session_state.get("benchmark-limit", QUICK_TIME)
        if "benchmark" not in st.session_state:
            st.caption("Create an original route plan to see both results side by side.")
        else:
            st.caption(f"Uses the same {budget:.0f}-second limit as your original plan for a fairer comparison.")
        capacity_text = st.text_input("Scenario vehicle capacity", value=str(instance.capacity),
                                      key="scenario-capacity", width=290)
        try:
            new_capacity = int(capacity_text)
            if new_capacity < 1:
                raise ValueError
        except ValueError:
            new_capacity = None
            st.error("Enter a positive whole number for vehicle capacity.")
        if st.button("Run capacity scenario", type="primary", disabled=new_capacity is None):
            run_plan(instance, "scenario", budget, capacity=new_capacity)
        if "scenario" in st.session_state:
            result, audit = st.session_state["scenario"]
            if result.capacity != new_capacity or st.session_state.get("scenario-limit") != budget:
                st.info("Run the scenario again to match the selected capacity and time limit.")
            else:
                if "benchmark" in st.session_state:
                    compare(st.session_state["benchmark"], (result, audit))
                show_plan(instance, result, audit, "scenario", budget)


if __name__ == "__main__":
    main()
