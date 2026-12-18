package com.example.inventory;

import static org.junit.jupiter.api.Assertions.*;

import java.io.StringReader;
import java.util.List;
import org.junit.jupiter.api.Test;

class CsvImporterTest {

    @Test
    void importsValidRowsAndSkipsBadOnes() throws Exception {
        String csv = "sku;name;category;price;quantity\n"
                + "A-1;Hammer;tools;12.50;4\n"
                + "\n"
                + "bad;row\n"
                + "B-1;Rake;garden;notanumber;3\n"
                + "C-1; Pan ;kitchen;30;1\n";
        List list = new CsvImporter().importProducts(new StringReader(csv));
        assertEquals(2, list.size());
        assertEquals("Pan", ((Product) list.get(1)).getName());
    }
}
