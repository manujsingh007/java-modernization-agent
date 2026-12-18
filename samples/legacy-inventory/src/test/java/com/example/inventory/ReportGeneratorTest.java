package com.example.inventory;

import static org.junit.jupiter.api.Assertions.*;

import java.util.Arrays;
import java.util.List;
import org.junit.jupiter.api.Test;

class ReportGeneratorTest {

    @Test
    void csvReportHasHeaderAndOneLinePerProduct() {
        List<Product> ps = Arrays.asList(
                new Product("A-1", "Hammer", "tools", 12.5, 4),
                new Product("B-1", "Rake", "garden", 8, 0));
        String csv = new ReportGenerator().csvReport(ps);
        String[] lines = csv.split("\n");
        assertEquals(3, lines.length);
        assertEquals("sku;name;category;price;quantity", lines[0]);
        assertTrue(lines[1].startsWith("A-1;Hammer;tools;"));
        assertTrue(lines[2].endsWith(";0"));
    }
}
