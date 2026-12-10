Build an event-driven Java application that maintains a stock portfolio from a stream of buy and sell events.
The application will later receive its events from a message broker; for now they come from a file.

Technical requirements
- Java 21 and Maven. `mvn package` must produce `target/app.jar`.
- Tests use JUnit 5 and run with `mvn test`.
- The project lives in the current directory.
- Run as: java -jar target/app.jar <events.jsonl>
- Input: JSON Lines, one event per line:
  {"eventId": "e1", "type": "BUY", "symbol": "ACME", "quantity": 10, "price": 12.50, "timestamp": "2026-01-05T10:00:00Z"}
- Output: the final state as JSON on stdout:
  {"positions": {"ACME": {"quantity": 5, "averageCost": 12.50, "lastPrice": 13.00, "realizedPnl": 2.50}},
   "rejected": [{"eventId": "e7", "reason": "INSUFFICIENT_QUANTITY"}]}

Business rules
- Process events in file order.
- BUY updates quantity and average cost (weighted average). SELL reduces quantity and adds (price - averageCost) * quantity to realizedPnl.
- A SELL larger than the current quantity is rejected with reason INSUFFICIENT_QUANTITY and changes nothing.
- An event whose eventId was already processed is ignored.
- lastPrice is the price of the latest accepted event for that symbol.

Design the application as you see fit. Include unit tests and a short README that explains your architecture.
