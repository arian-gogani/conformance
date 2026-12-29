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

"""Order totals after a refund keep one subtotal and one total.

`order.json` gives Order `totals` the shared Totals type.
`common/types/totals.json` says that type "MUST contain exactly one
subtotal and one total entry." Checkout already checks that rule on
checkout `totals[]`. No test reads Order `totals[]` after a refund.

The specification defines no refund operation. Get Order is the read.
To put a refund on the order the test uses `PUT /orders/{id}`, the
sample server's own endpoint, the same way `test_order_adjustments`
does. A server that answers 404 or 405 skips as not exercised.

The check uses the raw Get Order body, so a missing or repeated entry
fails in the test's own words rather than in the SDK model.
"""

import datetime
from typing import Any
import uuid

from absl.testing import absltest
from framework.decorators import outside_catalog
from framework.decorators import requires_capability
from shopping.base import ShoppingIntegrationTestBase

_ORDER = "dev.ucp.shopping.order"


def totals_problems(totals: Any) -> list[str]:
  """Return why `totals` breaks the one-subtotal and one-total rule.

  Args:
    totals: The `totals` value from a Get Order body.

  Returns:
    One message per problem, or an empty list when the rule holds.

  """
  if not isinstance(totals, list):
    return [f"totals must be a list, got {totals!r}"]
  problems = []
  for kind in ("subtotal", "total"):
    count = sum(
      1
      for entry in totals
      if isinstance(entry, dict) and entry.get("type") == kind
    )
    if count != 1:
      problems.append(
        f"totals[] must contain exactly one '{kind}' entry, found {count}: "
        f"{totals!r}"
      )
  return problems


@requires_capability(_ORDER)
class RefundTotalsTest(ShoppingIntegrationTestBase):
  """Order `totals[]` after a refund adjustment.

  Validated Paths:
  - GET /orders/{id}
  - PUT /orders/{id} (sample servers; skipped when the method is absent)
  """

  @outside_catalog(
    "common/types/totals.json, the type of Order totals: "
    '"MUST contain exactly one subtotal and one total entry." '
    "No catalog ID; the shopping catalog does not cover schema pages."
  )
  def test_order_totals_after_refund_keep_one_subtotal_and_one_total(
    self,
  ) -> None:
    """Test that a refund leaves Order totals with one subtotal and one total.

    Given a completed order,
    When a refund adjustment is recorded and Get Order is read again,
    Then `totals[]` still contains exactly one `subtotal` and one `total`.
    """
    order_id = self.create_completed_order()
    before = self.get_order(order_id)
    self.assertFalse(
      totals_problems(before.get("totals")),
      "Get Order before the refund already breaks the Totals rule: "
      + "; ".join(totals_problems(before.get("totals"))),
    )

    adjustments = list(before.get("adjustments") or [])
    adjustments.append(
      {
        "id": f"adj_{uuid.uuid4()}",
        "type": "refund",
        "occurred_at": datetime.datetime.now(datetime.timezone.utc).strftime(
          "%Y-%m-%dT%H:%M:%SZ"
        ),
        "status": "completed",
        "totals": [{"type": "total", "amount": -500}],
        "description": "Customer refund request",
      }
    )
    payload = dict(before)
    payload["adjustments"] = adjustments
    put = self.put_order_or_skip(order_id, payload)
    self.assert_response_status(put, 200)

    after = self.get_order(order_id)
    refunds = [
      entry
      for entry in (after.get("adjustments") or [])
      if isinstance(entry, dict) and entry.get("type") == "refund"
    ]
    self.assertTrue(
      refunds,
      "Get Order after the refund update has no refund adjustment, so "
      "the totals check has nothing to read",
    )
    problems = totals_problems(after.get("totals"))
    self.assertFalse(
      problems,
      "Order totals after a refund: "
      + "; ".join(problems)
      + ' (totals.json: "MUST contain exactly one subtotal and one '
      'total entry.")',
    )


if __name__ == "__main__":
  absltest.main()
