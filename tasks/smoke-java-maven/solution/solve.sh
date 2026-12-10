#!/usr/bin/env bash
# Reference solution (Harbor oracle agent): writes a minimal Maven project into /app.
set -euo pipefail
cd "${WORKDIR:-/app}"
mkdir -p src/main/java/app src/test/java/app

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
              <mainClass>app.Main</mainClass>
            </manifest>
          </archive>
        </configuration>
      </plugin>
    </plugins>
  </build>
</project>
POM

cat > src/main/java/app/Main.java <<'JAVA'
package app;

public final class Main {
    private Main() {}

    static long add(long a, long b) {
        return a + b;
    }

    public static void main(String[] args) {
        if (args.length != 2) {
            System.err.println("usage: java -jar target/app.jar <a> <b>");
            System.exit(2);
        }
        System.out.println(add(Long.parseLong(args[0]), Long.parseLong(args[1])));
    }
}
JAVA

cat > src/test/java/app/MainTest.java <<'JAVA'
package app;

import static org.junit.jupiter.api.Assertions.assertEquals;

import org.junit.jupiter.api.Test;

class MainTest {
    @Test
    void addsTwoNumbers() {
        assertEquals(5, Main.add(2, 3));
    }

    @Test
    void addsNegativeNumbers() {
        assertEquals(-1, Main.add(2, -3));
    }
}
JAVA
