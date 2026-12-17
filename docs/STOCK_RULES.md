# Stock calculation rules

## Quantity
No table stores a stock quantity. It is always calculated from the movement ledger:

    on hand (product, location) = SUM(quantity where destination = location)
                                - SUM(quantity where source = location)

| Type | Source | Destination | Effect |
|---|---|---|---|
| Stock in | - | required | adds |
| Stock out | required | - | removes |
| Transfer | required | required, different | moves; total unchanged |
| Adjustment | one of the two only | | corrects up or down; note required |

## What makes a movement valid
1. Quantity is above zero, with at most 2 decimal places.
2. Locations match the type (checked in code and by a database constraint).
3. Source stock at that location covers the quantity, unless the product has **Allow negative stock** ticked.
4. Movements are never edited or deleted. A mistake is fixed with another movement.

The product row is locked (`SELECT ... FOR UPDATE`) while a movement is posted, so two users cannot
both spend the same stock.

## Valuation: moving weighted average
Cost is averaged per product across all warehouses.

    new average = (on hand x old average + received qty x received cost) / (on hand + received qty)

- Stock out, transfer and removal adjustments leave the average unchanged.
- If on hand is zero or negative, the next receipt's cost becomes the average.
- A receipt with no cost uses the current average, or the product's cost price if there is no stock.
- Value = quantity x average cost, rounded half-up to 2 decimals per row. Currency is shown as USD.

Example: 10 @ 2.00 then 10 @ 4.00 gives an average of 3.00. Issue 5 (15 left), receive 5 @ 7.00:
(15 x 3 + 5 x 7) / 20 = 4.00.

## Reorder levels and alerts
- Product level: alert when total stock across all warehouses is **at or below** it.
- Reorder rule: an optional extra level for one product in one warehouse.
- A level of 0 turns the alert off. Inactive products are ignored.
- Alerts are shown on the dashboard and Reports page. No email is sent.

## Purchase orders
Draft -> Ordered -> Partially received -> Received. Draft or Ordered may be cancelled.
Each receipt creates stock-in movements at the line's cost. Received quantity is calculated from those
movements, and receiving more than is outstanding is rejected.
