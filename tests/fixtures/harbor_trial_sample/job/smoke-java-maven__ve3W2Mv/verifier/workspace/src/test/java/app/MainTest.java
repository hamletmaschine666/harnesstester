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
