package com.example.inventory;

import static org.junit.jupiter.api.Assertions.*;

import java.util.List;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

class InventoryServiceTest {

    private InventoryService inv;

    @BeforeEach
    void setUp() {
        inv = new InventoryService();
        inv.addProduct(new Product("A-1", "Hammer", "tools", 12.50, 4));
        inv.addProduct(new Product("A-2", "Saw", "tools", 20.00, 15));
        inv.addProduct(new Product("B-1", "Rake", "garden", 8.00, 4));
        inv.addProduct(new Product("C-1", "Pan", "kitchen", 30.00, 1));
    }

    @Test
    void findsBySku() {
        assertEquals("Saw", inv.findBySku("A-2").getName());
        assertNull(inv.findBySku("nope"));
    }

    @Test
    void findsByCategory() {
        assertEquals(2, inv.findByCategory("tools").size());
        assertTrue(inv.findByCategory("toys").isEmpty());
    }

    @Test
    void lowStockIsSortedByQuantityThenSku() {
        List low = inv.lowStock(5);
        assertEquals(3, low.size());
        assertEquals("C-1", ((Product) low.get(0)).getSku());
        assertEquals("A-1", ((Product) low.get(1)).getSku());
        assertEquals("B-1", ((Product) low.get(2)).getSku());
    }

    @Test
    void totalStockValue() {
        assertEquals(12.5 * 4 + 20 * 15 + 8 * 4 + 30, inv.totalStockValue(), 1e-9);
    }

    @Test
    void removeStock() {
        assertTrue(inv.removeStock("A-2", 5));
        assertEquals(10, inv.findBySku("A-2").getQuantity());
        assertFalse(inv.removeStock("A-2", 50));
        assertFalse(inv.removeStock("missing", 1));
        assertThrows(IllegalArgumentException.class, () -> inv.removeStock("A-2", 0));
    }

    @Test
    void rejectsNullProduct() {
        assertThrows(IllegalArgumentException.class, () -> inv.addProduct(null));
    }
}
