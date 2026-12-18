package com.example.inventory;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.Reader;
import java.util.ArrayList;
import java.util.List;
import java.util.StringTokenizer;

public class CsvImporter {

    /** Parses "sku;name;category;price;quantity" lines; skips the header and bad rows. */
    public List importProducts(Reader source) throws IOException {
        List result = new ArrayList();
        BufferedReader reader = null;
        try {
            reader = new BufferedReader(source);
            String line = reader.readLine();
            boolean first = true;
            while (line != null) {
                if (first) {
                    first = false;
                } else if (line.trim().length() > 0) {
                    StringTokenizer st = new StringTokenizer(line, ";");
                    if (st.countTokens() == 5) {
                        try {
                            String sku = st.nextToken().trim();
                            String name = st.nextToken().trim();
                            String category = st.nextToken().trim();
                            double price = Double.parseDouble(st.nextToken().trim());
                            int qty = Integer.parseInt(st.nextToken().trim());
                            result.add(new Product(sku, name, category, price, qty));
                        } catch (NumberFormatException ex) {
                            // ignore bad row
                        }
                    }
                }
                line = reader.readLine();
            }
        } finally {
            if (reader != null) {
                try {
                    reader.close();
                } catch (IOException ignored) {
                }
            }
        }
        return result;
    }
}
