"""Time-limited CVRP heuristics implemented in this project."""

from dataclasses import dataclass
from math import floor, hypot, isfinite
from random import Random
from time import perf_counter

from vrp import Instance

BENCHMARK_TIME = 30.0
BENCHMARK_SEED = 42


@dataclass(frozen=True)
class Result:
    routes: tuple[tuple[int, ...], ...] | None
    distance: int | None
    elapsed: float
    best_at: float | None
    improvements: list[tuple[float, int]]
    capacity: int
    seed: int
    status: str


def _distance_matrix(coordinates, expired):
    matrix = []
    for x, y in coordinates:
        row = []
        for index, (other_x, other_y) in enumerate(coordinates):
            if index % 1024 == 0 and expired():
                return None
            row.append(floor(hypot(x - other_x, y - other_y) + 0.5))
        matrix.append(row)
    return matrix


def _route_cost(route, matrix):
    previous = 0
    cost = 0
    for node in route:
        cost += matrix[previous][node]
        previous = node
    return cost + matrix[previous][0]


def _savings(matrix, demand, capacity, neighbors, expired, rng=None):
    """Merge endpoints of different routes in descending savings order."""
    options = []
    depot = matrix[0]
    count = len(demand)
    if count <= 600:
        candidates = (range(i + 1, count) for i in range(1, count))
    else:
        candidates = (neighbors[i] for i in range(1, count))
    for i, nearby in enumerate(candidates, 1):
        if expired():
            return None
        row = matrix[i]
        for j in nearby:
            if demand[i] + demand[j] > capacity:
                continue
            saving = depot[i] + depot[j] - row[j]
            if saving >= 0:
                priority = saving if rng is None else saving * rng.uniform(0.76, 1.24)
                options.append((priority, i, j))
    options.sort(reverse=True)
    routes = [[i] for i in range(count)]
    loads = list(demand)
    owner = list(range(count))
    for step, (_, i, j) in enumerate(options):
        if step % 256 == 0 and expired():
            break
        a, b = owner[i], owner[j]
        if a == b or loads[a] + loads[b] > capacity:
            continue
        left, right = routes[a], routes[b]
        if i not in (left[0], left[-1]) or j not in (right[0], right[-1]):
            continue
        if left[-1] != i:
            left.reverse()
        if right[0] != j:
            right.reverse()
        for node in right:
            owner[node] = a
        left.extend(right)
        loads[a] += loads[b]
        routes[b] = []
    return [route for route in routes[1:] if route]


class _Search:
    """Track positions, route loads and prefix loads for local search."""

    def __init__(self, routes, demand, capacity, matrix, neighbors):
        self.routes = routes
        self.demand = demand
        self.capacity = capacity
        self.matrix = matrix
        self.neighbors = neighbors
        self.owner = [0] * len(demand)
        self.position = [0] * len(demand)
        self.prefix = [[] for _ in routes]
        self.loads = [0] * len(routes)
        for index in range(len(routes)):
            self.refresh(index)

    def refresh(self, index):
        prefix = [0]
        for position, node in enumerate(self.routes[index]):
            self.owner[node] = index
            self.position[node] = position
            prefix.append(prefix[-1] + self.demand[node])
        self.prefix[index] = prefix
        self.loads[index] = prefix[-1]

    def improve(self, expired, rng, consider):
        routes, owner, position = self.routes, self.owner, self.position
        demand, matrix, loads, capacity = self.demand, self.matrix, self.loads, self.capacity
        order = list(range(1, len(demand)))
        while not expired():
            rng.shuffle(order)
            changed = False
            for u in order:
                if expired():
                    return
                a, i = owner[u], position[u]
                left = routes[a]
                before_u = left[i - 1] if i else 0
                after_u = left[i + 1] if i + 1 < len(left) else 0
                row_u = matrix[u]
                removal = matrix[before_u][after_u] - row_u[before_u] - row_u[after_u]
                for v in self.neighbors[u]:
                    b, j = owner[v], position[v]
                    right = routes[b]
                    before_v = right[j - 1] if j else 0
                    after_v = right[j + 1] if j + 1 < len(right) else 0
                    uv = row_u[v]
                    if a == b and i < j:
                        delta = matrix[before_u][v] + row_u[after_v] - row_u[before_u] - matrix[v][after_v]
                        if delta < 0:
                            left[i:j + 1] = reversed(left[i:j + 1])
                            self.refresh(a)
                            changed = True
                            break
                    if a == b or loads[b] + demand[u] <= capacity:
                        # Try insertion on either side of the neighboring customer.
                        insertion = None
                        if before_v != u and removal + row_u[before_v] + uv < matrix[before_v][v]:
                            insertion = j
                        elif after_v != u and removal + row_u[after_v] + uv < matrix[v][after_v]:
                            insertion = j + 1
                        if insertion is not None:
                            left.pop(i)
                            right.insert(insertion - int(a == b and i < j), u)
                            self.refresh(a)
                            if a != b:
                                self.refresh(b)
                            changed = True
                            break
                    if a == b:
                        continue
                    difference = demand[v] - demand[u]
                    row_v = matrix[v]
                    if loads[a] + difference <= capacity and loads[b] - difference <= capacity:
                        delta = (row_v[before_u] + row_v[after_u] + row_u[before_v] + row_u[after_v]
                                 - row_u[before_u] - row_u[after_u] - row_v[before_v] - row_v[after_v])
                        if delta < 0:
                            left[i], right[j] = v, u
                            self.refresh(a)
                            self.refresh(b)
                            changed = True
                            break
                    if uv + matrix[before_v][after_u] < row_u[after_u] + row_v[before_v]:
                        left_prefix, right_prefix = self.prefix[a][i + 1], self.prefix[b][j]
                        if (left_prefix + loads[b] - right_prefix <= capacity
                                and right_prefix + loads[a] - left_prefix <= capacity):
                            left[i + 1:], right[j:] = right[j:], left[i + 1:]
                            self.refresh(a)
                            self.refresh(b)
                            changed = True
                            break
            if changed:
                consider(routes)
            else:
                return

    def exchange_customers(self, expired, consider):
        """Swap customers across nearby routes, allowing a new insertion position."""
        routes = self.routes
        demand = self.demand
        matrix = self.matrix
        for a, left in enumerate(routes):
            if expired():
                return
            nearby = {
                self.owner[node] for u in left for node in self.neighbors[u][:12]
                if self.owner[node] > a
            }
            for b in sorted(nearby):
                if expired():
                    return
                right = routes[b]
                left_edges = list(zip([0, *left], [*left, 0]))
                right_edges = list(zip([0, *right], [*right, 0]))
                into_left = [_insertions(v, left_edges, matrix) for v in right]
                into_right = [_insertions(u, right_edges, matrix) for u in left]
                best = (0, 0, 0, 0, 0)
                for i, u in enumerate(left):
                    if expired():
                        return
                    before_u, after_u = left_edges[i][0], left_edges[i + 1][1]
                    remove_u = matrix[before_u][after_u] - matrix[before_u][u] - matrix[u][after_u]
                    for j, v in enumerate(right):
                        difference = demand[v] - demand[u]
                        if self.loads[a] + difference > self.capacity or self.loads[b] - difference > self.capacity:
                            continue
                        before_v, after_v = right_edges[j][0], right_edges[j + 1][1]
                        remove_v = matrix[before_v][after_v] - matrix[before_v][v] - matrix[v][after_v]
                        delta_left, pos_left = _after_removal(v, i, before_u, after_u, into_left[j], matrix)
                        delta_right, pos_right = _after_removal(u, j, before_v, after_v, into_right[i], matrix)
                        delta = remove_u + remove_v + delta_left + delta_right
                        if delta < best[0]:
                            best = (delta, i, j, pos_left, pos_right)
                if best[0] < 0:
                    _, i, j, pos_left, pos_right = best
                    u, v = left.pop(i), right.pop(j)
                    left.insert(pos_left, v)
                    right.insert(pos_right, u)
                    self.refresh(a)
                    self.refresh(b)
                    consider(routes)


def _insertions(node, edges, matrix):
    # Only two edges are removed. One of the best three old positions survives,
    # unless the newly joined edge offers a cheaper insertion.
    row = matrix[node]
    return sorted((row[a] + row[b] - matrix[a][b], i) for i, (a, b) in enumerate(edges))[:3]


def _after_removal(node, index, before, after, insertions, matrix):
    row = matrix[node]
    bridge = row[before] + row[after] - matrix[before][after]
    for cost, position in insertions:
        if position != index and position != index + 1 and cost < bridge:
            return cost, position - int(position > index)
    return bridge, index


def _ruin_repair(routes, demand, capacity, matrix, rng, strength, expired):
    count = len(demand) - 1
    anchor = rng.randint(1, count)
    if rng.random() < 0.8:
        distances = matrix[anchor]
        removed = sorted(range(1, count + 1), key=lambda node: distances[node] * rng.uniform(0.4, 1.6))
        removed = removed[:strength]
    else:
        removed = rng.sample(range(1, count + 1), strength)
    removed_set = set(removed)
    partial = [[node for node in route if node not in removed_set] for route in routes if route]
    partial = [route for route in partial if route]
    loads = [sum(demand[node] for node in route) for route in partial]
    removed.sort(key=lambda node: demand[node] * rng.uniform(0.35, 1.0), reverse=True)
    for node in removed:
        if expired():
            return None
        row = matrix[node]
        load = demand[node]
        best = (row[0] * 2, len(partial), 0)
        for index, route in enumerate(partial):
            if loads[index] + load > capacity:
                continue
            previous = 0
            for pos, following in enumerate(route):
                delta = row[previous] + row[following] - matrix[previous][following]
                if delta < best[0]:
                    best = (delta, index, pos)
                previous = following
            delta = row[previous] + row[0] - matrix[previous][0]
            if delta < best[0]:
                best = (delta, index, len(route))
        _, index, pos = best
        if index == len(partial):
            partial.append([node])
            loads.append(load)
        else:
            partial[index].insert(pos, node)
            loads[index] += load
    for route in partial:
        if rng.random() < 0.5:
            route.reverse()
    return partial


def solve(instance: Instance, *, time_limit=BENCHMARK_TIME, seed=BENCHMARK_SEED, capacity=None):
    """Solve from scratch. Use the original capacity and default settings for benchmarks."""
    started = perf_counter()
    if not isfinite(time_limit) or not 0 < time_limit <= BENCHMARK_TIME:
        raise ValueError("Time limit must be greater than zero and at most 30 seconds.")
    capacity = instance.capacity if capacity is None else capacity
    if not isinstance(capacity, int) or capacity < 1:
        raise ValueError("Capacity must be a positive integer.")
    if max(instance.demand) > capacity:
        return Result(None, None, perf_counter() - started, None, [], capacity, seed,
                      "A customer demand exceeds capacity, so no unsplit plan can serve this input.")
    if instance.customer_count == 0:
        elapsed = perf_counter() - started
        return Result((), 0, elapsed, elapsed, [(elapsed, 0)], capacity, seed, "Plan found.")

    # Reserve time for finalization and brief operating-system scheduling delays.
    deadline = started + time_limit - min(0.70, time_limit * 0.1)

    def expired():
        return perf_counter() >= deadline

    demand = instance.demand
    coordinates = instance.coordinates
    depot_x, depot_y = coordinates[0]
    incumbent = tuple((node,) for node in range(1, len(demand)))
    best_distance = sum(2 * floor(hypot(x - depot_x, y - depot_y) + 0.5) for x, y in coordinates)
    history = [(perf_counter() - started, best_distance)]
    matrix = _distance_matrix(coordinates, expired)

    def consider(routes):
        nonlocal incumbent, best_distance
        distance = sum(_route_cost(route, matrix) for route in routes if route)
        if distance < best_distance:
            incumbent = tuple(tuple(route) for route in routes if route)
            best_distance = distance
            history.append((perf_counter() - started, distance))
        return distance

    if matrix is not None and not expired() and best_distance:
        neighbors = [[]]
        for node, row in enumerate(matrix[1:], 1):
            if expired():
                break
            nearby = sorted(range(1, len(demand)), key=row.__getitem__)
            neighbors.append([v for v in nearby if v != node][:28])
        if len(neighbors) == len(demand) and not expired():
            rng = Random(seed)
            routes = _savings(matrix, demand, capacity, neighbors, expired)
            if routes is not None:
                consider(routes)
                search = _Search(routes, demand, capacity, matrix, neighbors)
                search.improve(expired, rng, consider)
                search.exchange_customers(expired, consider)

                search.improve(expired, rng, consider)
            current, current_cost = incumbent, best_distance
            failures = 0
            while not expired() and instance.customer_count > 2 and best_distance:
                before = best_distance
                count = instance.customer_count
                if failures and failures % 24 == 0:
                    candidate = _savings(matrix, demand, capacity, neighbors, expired, rng)
                else:
                    max_strength = min(40, max(3, count // 6))
                    strength = min(count, max_strength, rng.randint(3, 9) + failures // 2)
                    candidate = _ruin_repair(current, demand, capacity, matrix, rng, strength, expired)
                if candidate is None:
                    break
                consider(candidate)
                search = _Search(candidate, demand, capacity, matrix, neighbors)
                search.improve(expired, rng, consider)
                if failures % 3 == 0:
                    search.exchange_customers(expired, consider)

                    search.improve(expired, rng, consider)
                candidate_cost = consider(candidate)
                failures = 0 if best_distance < before else failures + 1
                if count <= 20 and failures >= 60:
                    break
                if candidate_cost <= current_cost or candidate_cost <= best_distance * 1.004 or failures % 12 == 0:
                    current = tuple(tuple(route) for route in candidate if route)
                    current_cost = candidate_cost
                if failures % 16 == 0:
                    current, current_cost = incumbent, best_distance

    ids = instance.ids
    routes = tuple((ids[0], *(ids[node] for node in route), ids[0]) for route in incumbent)
    return Result(routes, best_distance, perf_counter() - started, history[-1][0], history,
                  capacity, seed, "Plan found.")
