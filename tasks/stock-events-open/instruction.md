Build a Java application that maintains an investor's stock portfolio from buy and sell events.
The events will later arrive from a message broker; design for that, but no broker is needed now.

Technical requirements
- Java 21 and Maven. `mvn package` must produce `target/app.jar`.
- Tests use JUnit 5 and run with `mvn test`.
- The project lives in the current directory.

Use case: keep the portfolio up to date
1. The system receives a BUY or SELL event for a stock symbol with an event ID, a quantity, a price and a timestamp.
2. Events are applied in the order they arrive.
3. A BUY increases the position's quantity and updates its average cost as a weighted average.
4. A SELL decreases the quantity and adds (price - average cost) × quantity to the position's realized profit and loss.
5. The last price of a position is the price of the latest accepted event for that symbol.

Exceptions
- 4a. A SELL for more than the current quantity is rejected with the reason "insufficient quantity" and changes nothing.
- 2a. An event whose ID was already processed is ignored.

The investor must be able to see every position (quantity, average cost, last price, realized P&L) and every rejected event with its reason. You choose the interfaces.

Work test-first: write a failing test for each rule before implementing it.
Design the application as you see fit and include a short README that explains your architecture.
