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
from vrp import InputError, Instance, parse_vrp


PALETTE = qualitative.Dark24
ACCENT = "#087d71"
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


def show_plan(instance, result, audit, mode):
    if audit is None:
        st.warning(result.status)
        return

    with st.container(key=f"plan-metrics-{mode}"):
        distance, vehicles, timing, validation = st.columns(4)
        distance.metric("Total distance", f"{audit.distance:,}")
        vehicles.metric("Vehicles used", len(audit.routes))
        timing.metric("Optimization time", f"{result.elapsed:.3f} s")
        validation.metric("Feasibility", "Verified", help="Customer coverage, depot stops, capacity, and distance were checked independently.")
    st.caption(f"Best plan found at {result.best_at:.3f} s · Capacity {result.capacity:,} per vehicle")

    with st.container(border=True):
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

        routes_tab, details_tab, progress_tab = st.tabs(["Route map", "Vehicle details", "Search progress"])
        with routes_tab:
            st.caption("The teal diamond marks the depot. Hover over a stop for its visit order and demand.")
            st.plotly_chart(route_map(instance, audit.routes, selected), width="stretch", config=CHART_OPTIONS)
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
                    st.markdown(f"**Vehicle {selected} visit sequence**")
                    st.write(rows[0]["Visit sequence"])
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
    metrics = (
        ("Vehicle capacity", original.capacity, scenario.capacity),
        ("Total distance", original.distance, scenario.distance),
        ("Vehicles used", len(original.routes), len(scenario.routes)),
    )
    rows = [
        {"Measure": label, "Benchmark": before, "Scenario": after, "Change": f"{after - before:+,}"}
        for label, before, after in metrics
    ]
    st.dataframe(rows, hide_index=True, width="stretch")
    st.caption("Each column shows a separately optimized plan using the capacity shown.")


def run_plan(instance, mode, capacity=None):
    st.session_state.pop(f"{mode}-route", None)
    with st.spinner("Optimizing routes and checking feasibility…"):
        try:
            st.session_state[mode] = calculate(instance, capacity=capacity)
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
    if st.session_state.get(upload_key()) is not None or st.session_state.get("demo-active"):
        with st.container(border=True, key="active-input"):
            upload = network_picker()
    else:
        with st.container(key="intro"):
            hero, inputs = st.columns([1.35, 1], vertical_alignment="center")
            with hero:
                st.html("""
                    <section class="rq-hero">
                        <h1>Plan better<br>delivery routes.</h1>
                        <p>Find feasible routes, inspect every stop and compare how vehicle capacity affects your fleet.</p>
                    </section>
                """)
            with inputs, st.container(border=True, key="upload-card"):
                st.subheader("Choose a delivery network")
                upload = network_picker()
    return upload


def network_picker():
    upload = st.file_uploader(
        "Upload a .vrp file", type=["vrp"], key=upload_key(),
        help="Use a single-depot CVRP file with EUC_2D distances.",
    )
    if upload is not None:
        st.session_state["demo-active"] = False
        st.button("Replace file", on_click=replace_file)
    elif st.session_state.get("demo-active"):
        if st.button("Clear demo", width="stretch"):
            st.session_state["demo-active"] = False
            st.rerun()
    elif st.button("Try demo network", type="primary", width="stretch"):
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
        for key in ("benchmark", "scenario", "benchmark-route", "scenario-route", "scenario-capacity"):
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
        st.caption("Default benchmark · Original capacity · Unrestricted fleet · Up to 30 seconds")
        run_demo = st.session_state.pop("demo-run-requested", False)
        caption = "Optimize again" if "benchmark" in st.session_state else "Optimize routes"
        if st.button(caption, key="run-benchmark", type="primary") or (run_demo and demo_enabled):
            run_plan(instance, "benchmark")
        if "benchmark" in st.session_state:
            show_plan(instance, *st.session_state["benchmark"], "benchmark")

    with scenario_tab:
        st.write("Change vehicle capacity to see the effect on distance and vehicles used.")
        if "benchmark" not in st.session_state:
            st.caption("Run the default benchmark in Route plan to see both results side by side.")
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
            run_plan(instance, "scenario", capacity=new_capacity)
        if "scenario" in st.session_state:
            result, audit = st.session_state["scenario"]
            if result.capacity != new_capacity:
                st.info("Run the scenario to update the plan for the selected capacity.")
            else:
                if "benchmark" in st.session_state:
                    compare(st.session_state["benchmark"], (result, audit))
                show_plan(instance, result, audit, "scenario")


if __name__ == "__main__":
    main()
