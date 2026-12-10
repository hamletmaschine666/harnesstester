#!/usr/bin/env bash
# Reference solution (Harbor oracle agent): a plain-JDK stock portfolio, no external libraries.
set -euo pipefail
cd "${WORKDIR:-/app}"
mkdir -p src/main/java/portfolio src/test/java/portfolio

cat > pom.xml <<'POM'
<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0"
         xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
         xsi:schemaLocation="http://maven.apache.org/POM/4.0.0 https://maven.apache.org/xsd/maven-4.0.0.xsd">
  <modelVersion>4.0.0</modelVersion>
  <groupId>app</groupId>
  <artifactId>app</artifactId>
  <version>1.0.0</version>
  <packaging>jar</packaging>
  <properties>
    <maven.compiler.release>21</maven.compiler.release>
    <project.build.sourceEncoding>UTF-8</project.build.sourceEncoding>
  </properties>
  <dependencies>
    <dependency>
      <groupId>org.junit.jupiter</groupId>
      <artifactId>junit-jupiter</artifactId>
      <version>5.11.4</version>
      <scope>test</scope>
    </dependency>
  </dependencies>
  <build>
    <finalName>app</finalName>
    <plugins>
      <plugin>
        <groupId>org.apache.maven.plugins</groupId>
        <artifactId>maven-surefire-plugin</artifactId>
        <version>3.5.2</version>
      </plugin>
      <plugin>
        <groupId>org.apache.maven.plugins</groupId>
        <artifactId>maven-jar-plugin</artifactId>
        <version>3.4.2</version>
        <configuration>
          <archive>
            <manifest>
              <mainClass>portfolio.Main</mainClass>
            </manifest>
          </archive>
        </configuration>
      </plugin>
    </plugins>
  </build>
</project>
POM

cat > src/main/java/portfolio/Event.java <<'JAVA'
package portfolio;

/** A BUY or SELL event as read from one JSON line. */
public record Event(String eventId, String type, String symbol, long quantity, double price, String timestamp) {}
JAVA

cat > src/main/java/portfolio/FlatJson.java <<'JAVA'
package portfolio;

import java.util.LinkedHashMap;
import java.util.Map;

/** Minimal parser for one flat JSON object with string and number values. */
final class FlatJson {
    private final String s;
    private int i;

    private FlatJson(String s) {
        this.s = s;
    }

    static Map<String, Object> parse(String line) {
        return new FlatJson(line).object();
    }

    private Map<String, Object> object() {
        Map<String, Object> out = new LinkedHashMap<>();
        expect('{');
        skipWs();
        if (peek() == '}') {
            i++;
            return out;
        }
        while (true) {
            skipWs();
            String key = string();
            skipWs();
            expect(':');
            skipWs();
            out.put(key, value());
            skipWs();
            char c = s.charAt(i++);
            if (c == '}') {
                return out;
            }
            if (c != ',') {
                throw new IllegalArgumentException("expected , or } at " + (i - 1));
            }
        }
    }

    private Object value() {
        char c = peek();
        if (c == '"') {
            return string();
        }
        int start = i;
        while (i < s.length() && "+-0123456789.eE".indexOf(s.charAt(i)) >= 0) {
            i++;
        }
        return Double.parseDouble(s.substring(start, i));
    }

    private String string() {
        expect('"');
        StringBuilder b = new StringBuilder();
        while (true) {
            char c = s.charAt(i++);
            if (c == '"') {
                return b.toString();
            }
            if (c == '\\') {
                char e = s.charAt(i++);
                switch (e) {
                    case 'n' -> b.append('\n');
                    case 't' -> b.append('\t');
                    case 'u' -> {
                        b.append((char) Integer.parseInt(s.substring(i, i + 4), 16));
                        i += 4;
                    }
                    default -> b.append(e);
                }
            } else {
                b.append(c);
            }
        }
    }

    private char peek() {
        return s.charAt(i);
    }

    private void expect(char c) {
        if (s.charAt(i++) != c) {
            throw new IllegalArgumentException("expected " + c + " at " + (i - 1));
        }
    }

    private void skipWs() {
        while (i < s.length() && Character.isWhitespace(s.charAt(i))) {
            i++;
        }
    }
}
JAVA

cat > src/main/java/portfolio/Portfolio.java <<'JAVA'
package portfolio;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;

/** Applies events in order and keeps positions, rejections and seen event IDs. */
public final class Portfolio {
    /** Mutable position of one symbol. */
    public static final class Position {
        long quantity;
        double averageCost;
        double lastPrice;
        double realizedPnl;
    }

    public record Rejection(String eventId, String reason) {}

    private final Map<String, Position> positions = new TreeMap<>();
    private final List<Rejection> rejected = new ArrayList<>();
    private final Set<String> seen = new HashSet<>();

    public void apply(Event e) {
        if (!seen.add(e.eventId())) {
            return;
        }
        Position p = positions.get(e.symbol());
        if ("BUY".equals(e.type())) {
            if (p == null) {
                p = new Position();
                positions.put(e.symbol(), p);
            }
            double cost = p.averageCost * p.quantity + e.price() * e.quantity();
            p.quantity += e.quantity();
            p.averageCost = cost / p.quantity;
            p.lastPrice = e.price();
        } else if ("SELL".equals(e.type())) {
            if (p == null || e.quantity() > p.quantity) {
                rejected.add(new Rejection(e.eventId(), "INSUFFICIENT_QUANTITY"));
                return;
            }
            p.realizedPnl += (e.price() - p.averageCost) * e.quantity();
            p.quantity -= e.quantity();
            p.lastPrice = e.price();
        } else {
            rejected.add(new Rejection(e.eventId(), "UNKNOWN_TYPE"));
        }
    }

    public Map<String, Position> positions() {
        return positions;
    }

    public List<Rejection> rejected() {
        return rejected;
    }

    public String toJson() {
        StringBuilder b = new StringBuilder("{\"positions\": {");
        String sep = "";
        for (Map.Entry<String, Position> en : positions.entrySet()) {
            Position p = en.getValue();
            b.append(sep).append(quote(en.getKey())).append(": {")
                .append("\"quantity\": ").append(p.quantity)
                .append(", \"averageCost\": ").append(num(p.averageCost))
                .append(", \"lastPrice\": ").append(num(p.lastPrice))
                .append(", \"realizedPnl\": ").append(num(p.realizedPnl))
                .append('}');
            sep = ", ";
        }
        b.append("}, \"rejected\": [");
        sep = "";
        for (Rejection r : rejected) {
            b.append(sep).append("{\"eventId\": ").append(quote(r.eventId()))
                .append(", \"reason\": ").append(quote(r.reason())).append('}');
            sep = ", ";
        }
        return b.append("]}").toString();
    }

    private static String num(double d) {
        return Double.toString(Math.round(d * 1_000_000d) / 1_000_000d);
    }

    private static String quote(String s) {
        return '"' + s.replace("\\", "\\\\").replace("\"", "\\\"") + '"';
    }
}
JAVA

cat > src/main/java/portfolio/Main.java <<'JAVA'
package portfolio;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;

/** Reads a JSON Lines event file and prints the final portfolio as JSON. */
public final class Main {
    private Main() {}

    static Event toEvent(Map<String, Object> m) {
        return new Event(
            (String) m.get("eventId"),
            (String) m.get("type"),
            (String) m.get("symbol"),
            Math.round((Double) m.get("quantity")),
            (Double) m.get("price"),
            (String) m.getOrDefault("timestamp", ""));
    }

    public static void main(String[] args) throws IOException {
        if (args.length != 1) {
            System.err.println("usage: java -jar target/app.jar <events.jsonl>");
            System.exit(2);
        }
        Portfolio portfolio = new Portfolio();
        for (String line : Files.readAllLines(Path.of(args[0]))) {
            if (!line.isBlank()) {
                portfolio.apply(toEvent(FlatJson.parse(line)));
            }
        }
        System.out.println(portfolio.toJson());
    }
}
JAVA

cat > src/test/java/portfolio/PortfolioTest.java <<'JAVA'
package portfolio;

import static org.junit.jupiter.api.Assertions.assertEquals;

import org.junit.jupiter.api.Test;

class PortfolioTest {
    private static Event ev(String id, String type, long q, double price) {
        return new Event(id, type, "ACME", q, price, "2026-01-05T10:00:00Z");
    }

    @Test
    void weightedAverageAndRealizedPnl() {
        Portfolio p = new Portfolio();
        p.apply(ev("e1", "BUY", 10, 10.0));
        p.apply(ev("e2", "BUY", 10, 20.0));
        p.apply(ev("e3", "SELL", 5, 30.0));
        Portfolio.Position pos = p.positions().get("ACME");
        assertEquals(15, pos.quantity);
        assertEquals(15.0, pos.averageCost, 1e-9);
        assertEquals(75.0, pos.realizedPnl, 1e-9);
        assertEquals(30.0, pos.lastPrice, 1e-9);
    }

    @Test
    void oversellIsRejectedAndChangesNothing() {
        Portfolio p = new Portfolio();
        p.apply(ev("e1", "BUY", 5, 10.0));
        p.apply(ev("e2", "SELL", 10, 12.0));
        assertEquals(5, p.positions().get("ACME").quantity);
        assertEquals(10.0, p.positions().get("ACME").lastPrice, 1e-9);
        assertEquals("INSUFFICIENT_QUANTITY", p.rejected().get(0).reason());
    }

    @Test
    void duplicateEventIsIgnored() {
        Portfolio p = new Portfolio();
        p.apply(ev("e1", "BUY", 10, 10.0));
        p.apply(ev("e1", "BUY", 10, 20.0));
        assertEquals(10, p.positions().get("ACME").quantity);
    }

    @Test
    void parsesFlatJson() {
        Event e = Main.toEvent(FlatJson.parse(
            "{\"eventId\": \"e1\", \"type\": \"BUY\", \"symbol\": \"ACME\", \"quantity\": 10, \"price\": 12.50, \"timestamp\": \"t\"}"));
        assertEquals(10, e.quantity());
        assertEquals(12.5, e.price(), 1e-9);
    }
}
JAVA

cat > README.md <<'MD'
# Stock portfolio (reference solution)

Transaction-script style: `Main` reads JSON Lines with a tiny flat-JSON parser (`FlatJson`),
maps each line to an `Event` and applies it to `Portfolio`, which holds positions, rejections
and the set of processed event IDs, and renders the final state as JSON.
MD
