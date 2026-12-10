# RouteIQ

RouteIQ solves single-depot, homogeneous capacitated vehicle routing instances. Upload a compatible `.vrp` file and run the default benchmark, then inspect verified routes and compare vehicle capacity scenarios.

## Use the app

1. Upload an instance and select **Optimize routes**. To explore with synthetic data, select **Try demo network**. The demo runs the same solver on a small example.
2. In **Fleet overview**, inspect utilization, spare capacity, and the fleet-size lower bound implied by demand. Use **Vehicle to inspect** to highlight a route and see a stop-by-stop table. Download the CSV or full JSON plan from the same toolbar.
3. Open **Compare capacity** to see how distance, vehicle count, and fleet utilization change. The upload control at the top stays available to replace or remove the active input.

## Run locally

Use Python 3.12. In Windows PowerShell, from the project folder:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

On macOS or Linux, use `.venv/bin/python` for the last two commands.

## Reproduce the benchmark

```powershell
.\.venv\Scripts\python.exe routing.py path\to\your-instance.vrp
```

The command accepts multiple input paths. Each result includes complete routes with original node IDs, integer distance, actual optimization time, time to best plan, and the improvement history. Add `--summary` for compact output. The UI and CLI both use `routing.calculate`. Use `--trial-seconds` for shorter development trials.

Supported files declare `TYPE: CVRP`, `EDGE_WEIGHT_TYPE: EUC_2D`, a positive capacity, matching coordinate and demand sections, and a single depot with zero demand. The default benchmark uses the uploaded capacity, an unrestricted fleet, seed 42, and a maximum of 30 seconds of wall-clock optimization time. Search duration can affect how many seeded iterations fit in the time budget. Each edge is rounded individually. Validation recomputes distances and independently checks coverage, depot placement, and capacity. The heuristic returns the best feasible plan it has found so far.

## Deploy

Publish the source code, dependency file, and documentation to the intended public repository. Review staged files and history before pushing. On Streamlit Community Cloud, choose that repository and branch, set the entry point to `app.py`, and select Python 3.12. To verify the deployment, open the public URL and upload a compatible instance. The app stores results only in the active Streamlit session and solves from the uploaded data.
