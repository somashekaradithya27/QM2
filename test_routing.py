"""Regression checks for parsing, timing, feasibility and benchmark output."""

from random import Random
import unittest

from routing import calculate
from vrp import InputError, Instance, audit_routes, parse_vrp


SAMPLE = """NAME : example
TYPE : CVRP
DIMENSION : 4
EDGE_WEIGHT_TYPE : EUC_2D
CAPACITY : 5
NODE_COORD_SECTION
4 1 1
9 0 0
2 2 2
8 3 2
DEMAND_SECTION
8 2
9 0
4 2
2 2
DEPOT_SECTION
9
-1
EOF
"""


class RoutingTests(unittest.TestCase):
    def test_nonsequential_ids_and_edge_rounding(self):
        instance = parse_vrp(SAMPLE.encode())
        audit = audit_routes(instance, [(9, 4, 2, 9), (9, 8, 9)], 5)
        self.assertTrue(audit.feasible)
        self.assertEqual(audit.routes[0].sequence, (9, 4, 2, 9))
        self.assertEqual(audit.routes[0].distance, 1 + 1 + 3)

    def test_malformed_instance(self):
        for malformed in (SAMPLE.replace("4 2\n", "4 -2\n"),
                          SAMPLE.replace("9\n-1", "7\n-1"),
                          SAMPLE.replace("EUC_2D", "GEO")):
            with self.assertRaises(InputError):
                parse_vrp(malformed)

    def test_audit_detects_coverage_load_and_depot_errors(self):
        instance = parse_vrp(SAMPLE)
        audit = audit_routes(instance, [(9, 4, 4, 2, 9), (9, 8, 8)], 5)
        for message in ("return", "exceeds", "Missing", "Repeated"):
            self.assertTrue(any(message in error for error in audit.errors))

    def test_capacity_scenario(self):
        instance = parse_vrp(SAMPLE)
        result, audit = calculate(instance, capacity=1)
        self.assertIsNone(result.routes)
        self.assertIsNone(audit)
        result, audit = calculate(instance, capacity=2)
        self.assertTrue(audit.feasible)
        self.assertEqual(len(audit.routes), 3)
        self.assertEqual(result.capacity, 2)

    def test_local_search_retains_valid_incumbents(self):
        rng = Random(17)
        for size in [3, 8, 25, 52, 90]:
            instance = Instance("synthetic", tuple(range(1, size + 1)),
                                tuple((rng.randrange(-30, 31), rng.randrange(-30, 31)) for _ in range(size)),
                                (0, *(rng.randrange(0, 13) for _ in range(size - 1))), 30)
            result, audit = calculate(instance, time_limit=0.38)
            self.assertTrue(audit.feasible)
            self.assertLess(result.elapsed, 0.38)
            self.assertLessEqual(result.best_at, result.elapsed)
            self.assertEqual(result.improvements[-1], (result.best_at, result.distance))
            self.assertTrue(all(a[1] > b[1] for a, b in zip(result.improvements, result.improvements[1:])))


if __name__ == "__main__":
    unittest.main()
