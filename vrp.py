"""Parse single-depot EUC_2D CVRP instances and independently audit routes."""

from collections import Counter
from dataclasses import dataclass
from math import floor, hypot, isfinite


class InputError(ValueError):
    """An upload is malformed or uses an unsupported problem format."""


@dataclass(frozen=True)
class Instance:
    name: str
    ids: tuple[int, ...]  # Depot first. Solver routes use these positional indices.
    coordinates: tuple[tuple[float, float], ...]
    demand: tuple[int, ...]
    capacity: int

    @property
    def customer_count(self):
        return len(self.ids) - 1


@dataclass(frozen=True)
class RouteSummary:
    sequence: tuple[int, ...]
    distance: int
    load: int


@dataclass(frozen=True)
class Audit:
    routes: tuple[RouteSummary, ...]
    distance: int
    errors: tuple[str, ...]

    @property
    def feasible(self):
        return not self.errors


def edge_distance(a, b):
    return floor(hypot(a[0] - b[0], a[1] - b[1]) + 0.5)


def parse_vrp(data: str | bytes) -> Instance:
    if isinstance(data, bytes):
        try:
            data = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise InputError("The file must be UTF-8 or ASCII text.") from exc
    data = data.removeprefix("\ufeff")
    headers = {}
    rows = {"NODE_COORD_SECTION": {}, "DEMAND_SECTION": {}, "DEPOT_SECTION": []}
    seen_sections = set()
    section = None
    for number, raw in enumerate(data.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        if line.upper() == "EOF":
            break
        if line.upper() in rows:
            section = line.upper()
            if section in seen_sections:
                raise InputError(f"Line {number}: repeated {section}.")
            seen_sections.add(section)
            continue
        try:
            if section is None:
                if ":" in line:
                    key, value = line.split(":", 1)
                else:
                    key, value = line.split(maxsplit=1)
                key = key.strip().upper()
                if key != "COMMENT" and key in headers:
                    raise ValueError(f"repeated header {key}")
                headers[key] = value.strip()
            elif section == "DEPOT_SECTION":
                rows[section].extend(int(token) for token in line.split())
            else:
                token, *values = line.split()
                node = int(token)
                if node <= 0 or node in rows[section]:
                    raise ValueError("node IDs must be positive and unique within each section")
                if section == "NODE_COORD_SECTION":
                    x, y = map(float, values)
                    if not all(isfinite(v) and abs(v) <= 1e100 for v in (x, y)):
                        raise ValueError("coordinates must be finite and within numeric range")
                    rows[section][node] = (x, y)
                else:
                    value, = map(int, values)
                    if value < 0:
                        raise ValueError("demand must be nonnegative")
                    rows[section][node] = value
        except ValueError as exc:
            raise InputError(f"Line {number}: {exc}.") from exc

    if headers.get("TYPE", "").upper() != "CVRP":
        raise InputError("TYPE must be CVRP.")
    if headers.get("EDGE_WEIGHT_TYPE", "").upper() != "EUC_2D":
        raise InputError("EDGE_WEIGHT_TYPE must be EUC_2D.")
    try:
        dimension = int(headers["DIMENSION"])
        capacity = int(headers["CAPACITY"])
    except (KeyError, ValueError) as exc:
        raise InputError("DIMENSION and CAPACITY must be declared as integers.") from exc
    if dimension < 1 or capacity < 1:
        raise InputError("DIMENSION and CAPACITY must be positive.")
    coordinates = rows["NODE_COORD_SECTION"]
    demands = rows["DEMAND_SECTION"]
    depots = rows["DEPOT_SECTION"]
    if len(coordinates) != dimension or coordinates.keys() != demands.keys():
        raise InputError("Coordinate and demand IDs must match each other and DIMENSION.")
    if len(depots) != 2 or depots[-1] != -1 or depots[0] not in coordinates:
        raise InputError("DEPOT_SECTION must contain one known depot ID followed by -1.")
    depot = depots[0]
    if demands[depot] != 0:
        raise InputError("The depot demand must be zero.")

    ids = (depot, *sorted(coordinates.keys() - {depot}))
    return Instance(
        headers.get("NAME") or "Uploaded CVRP",
        ids,
        tuple(coordinates[node] for node in ids),
        tuple(demands[node] for node in ids),
        capacity,
    )


def audit_routes(instance: Instance, routes, capacity: int) -> Audit:
    """Check published routes using their original IDs and source coordinates."""
    depot = instance.ids[0]
    positions = {node: i for i, node in enumerate(instance.ids)}
    counts = Counter()
    summaries = []
    errors = []
    for number, route in enumerate(routes, 1):
        if len(route) < 3 or route[0] != depot or route[-1] != depot:
            errors.append(f"Route {number} must leave the depot, visit customers, and return.")
            continue
        customers = route[1:-1]
        if depot in customers or any(node not in positions for node in customers):
            errors.append(f"Route {number} contains an unknown node or an intermediate depot.")
            continue
        counts.update(customers)
        load = sum(instance.demand[positions[node]] for node in customers)
        if load > capacity:
            errors.append(f"Route {number} load {load} exceeds capacity {capacity}.")
        distance = sum(
            edge_distance(instance.coordinates[positions[a]], instance.coordinates[positions[b]])
            for a, b in zip(route, route[1:])
        )
        summaries.append(RouteSummary(tuple(route), distance, load))

    missing = [node for node in instance.ids[1:] if not counts[node]]
    repeated = [node for node, count in counts.items() if count > 1]
    for label, nodes in (("Missing", missing), ("Repeated", repeated)):
        if nodes:
            sample = ", ".join(str(node) for node in nodes[:8])
            errors.append(f"{label} customers ({len(nodes)}): {sample}.")
    return Audit(tuple(summaries), sum(route.distance for route in summaries), tuple(errors))
