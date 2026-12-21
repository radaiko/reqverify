# Orders specification

### Requirement: REQ-ORD-01
Orders placed at or after 09:00 are blocked.

#### Scenario: cutoff
- Given the clock is 09:00
- When an order is submitted
- Then it is rejected

### Requirement: REQ-ORD-02
A reminder is sent for each accepted order.

### Requirement: REQ-ORD-03
A receipt is generated for every accepted order.

### Requirement: REQ-ORD-04
Orders can be cancelled before the cutoff.
