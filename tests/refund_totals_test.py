#   Copyright 2026 UCP Authors
#
#   Licensed under the Apache License, Version 2.0 (the "License");
#   you may not use this file except in compliance with the License.
#   You may obtain a copy of the License at
#
#       http://www.apache.org/licenses/LICENSE-2.0
#
#   Unless required by applicable law or agreed to in writing, software
#   distributed under the License is distributed on an "AS IS" BASIS,
#   WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#   See the License for the specific language governing permissions and
#   limitations under the License.

"""Unit tests for the order-totals check after a refund.

`shopping.order.refund_totals_test` records a refund with
`PUT /orders/{id}` and then reads Get Order. The scripted store answers
only Get Order, so these tests use a subclass that accepts the PUT, keeps
a refund adjustment, and can break `totals[]` in one named way.
"""

import copy
import json
import unittest

import httpx
from framework.outcomes import NOT_EXERCISED
from shopping.order import refund_totals_test
from tests import strict_store

METHOD = "test_order_totals_after_refund_keep_one_subtotal_and_one_total"


class _RefundStore(strict_store.StrictStore):
  """A store that records a refund on PUT and may then break totals.

  Args:
    accept_put: Answer PUT /orders/{id}. False keeps the parent's 405.
    fault: How Get Order breaks totals after the refund. None: leave
      them. "drop_total": remove the `total` entry. "two_totals": add a
      second `total`. "drop_subtotal": remove the `subtotal` entry.
      "drop_refund": keep the PUT's 200 but do not store the adjustment.

  """

  def __init__(self, accept_put: bool = True, fault: str | None = None) -> None:
    super().__init__()
    self.accept_put = accept_put
    self.fault = fault

  def handle(self, request: httpx.Request) -> httpx.Response:
    """Route PUT /orders/{id}; leave every other request to the parent."""
    path = request.url.path
    prefix = httpx.URL(strict_store.ENDPOINT).path
    if path.startswith(prefix):
      route = path[len(prefix) :].strip("/").split("/")
      if len(route) == 2 and route[0] == "orders" and request.method == "PUT":
        return self._put_order(route[1], request)
    response = super().handle(request)
    if (
      self.fault
      and request.method == "GET"
      and path.startswith(prefix)
      and "/orders/" in path
      and response.status_code == 200
    ):
      return self._break_totals(response)
    return response

  def _put_order(self, order_id: str, request: httpx.Request) -> httpx.Response:
    """Store the refund the platform sent, unless this store refuses PUT."""
    if not self.accept_put:
      return httpx.Response(405, json={"detail": "Method Not Allowed"})
    order = self.orders.get(order_id)
    if order is None:
      return httpx.Response(404, json={"detail": "Order not found"})
    body = json.loads(request.content) if request.content else {}
    if self.fault != "drop_refund":
      order["adjustments"] = copy.deepcopy(body.get("adjustments") or [])
    return httpx.Response(200, json=copy.deepcopy(order))

  def _break_totals(self, response: httpx.Response) -> httpx.Response:
    """Return Get Order with `totals[]` broken in the configured way."""
    body = response.json()
    if not body.get("adjustments"):
      return response
    totals = list(body.get("totals") or [])
    if self.fault == "drop_total":
      totals = [entry for entry in totals if entry.get("type") != "total"]
    elif self.fault == "two_totals":
      total = next(
        (entry for entry in totals if entry.get("type") == "total"),
        {"type": "total", "amount": 0},
      )
      totals.append(dict(total))
    elif self.fault == "drop_subtotal":
      totals = [entry for entry in totals if entry.get("type") != "subtotal"]
    else:
      return response
    body["totals"] = totals
    return httpx.Response(200, json=body)


def _wired(store: _RefundStore):
  """Return the suite test wired to `store`."""
  return strict_store.wired(refund_totals_test.RefundTotalsTest, METHOD, store)


class TotalsProblemsTest(unittest.TestCase):
  """The helper that reads `totals[]`."""

  def test_one_subtotal_and_one_total_is_clean(self) -> None:
    """A well-formed list reports nothing."""
    self.assertEqual(
      refund_totals_test.totals_problems(
        [
          {"type": "subtotal", "amount": 100},
          {"type": "total", "amount": 100},
        ]
      ),
      [],
    )

  def test_missing_total_is_a_problem(self) -> None:
    """A list with no `total` names that entry."""
    problems = refund_totals_test.totals_problems(
      [{"type": "subtotal", "amount": 100}]
    )
    self.assertTrue(any("total" in problem for problem in problems))


class RefundTotalsSuiteTest(unittest.TestCase):
  """The suite test against a store that refunds."""

  def test_passes_when_totals_stay_intact(self) -> None:
    """A refund that leaves one subtotal and one total passes."""
    store = _RefundStore()
    getattr(_wired(store), METHOD)()

  def test_fails_when_the_total_is_dropped(self) -> None:
    """Dropping `total` after the refund fails."""
    message = strict_store.failure(
      getattr(_wired(_RefundStore(fault="drop_total")), METHOD)
    )
    self.assertIn("exactly one 'total'", message)

  def test_fails_when_two_totals_are_returned(self) -> None:
    """A second `total` after the refund fails."""
    message = strict_store.failure(
      getattr(_wired(_RefundStore(fault="two_totals")), METHOD)
    )
    self.assertIn("exactly one 'total'", message)
    self.assertIn("found 2", message)

  def test_fails_when_the_subtotal_is_dropped(self) -> None:
    """Dropping `subtotal` after the refund fails."""
    message = strict_store.failure(
      getattr(_wired(_RefundStore(fault="drop_subtotal")), METHOD)
    )
    self.assertIn("exactly one 'subtotal'", message)

  def test_fails_when_the_refund_is_not_stored(self) -> None:
    """A PUT that does not leave a refund on Get Order fails."""
    message = strict_store.failure(
      getattr(_wired(_RefundStore(fault="drop_refund")), METHOD)
    )
    self.assertIn("no refund adjustment", message)

  def test_skips_when_put_is_absent(self) -> None:
    """A server with only Get Order skips as not exercised."""
    category, detail = strict_store.skipped(
      getattr(_wired(_RefundStore(accept_put=False)), METHOD)
    )
    self.assertEqual(category, NOT_EXERCISED)
    self.assertIn("405", detail)
