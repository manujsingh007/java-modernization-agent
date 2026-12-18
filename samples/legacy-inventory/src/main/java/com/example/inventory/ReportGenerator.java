package com.example.inventory;

import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Iterator;
import java.util.List;

public class ReportGenerator {

    private static final SimpleDateFormat DATE_FORMAT = new SimpleDateFormat("yyyy-MM-dd");

    public String csvReport(List products) {
        String out = "sku;name;category;price;quantity\n";
        Iterator it = products.iterator();
        while (it.hasNext()) {
            Product p = (Product) it.next();
            out = out + p.getSku() + ";" + p.getName() + ";" + p.getCategory() + ";"
                    + String.format("%.2f", new Object[] { new Double(p.getPrice()) }) + ";"
                    + new Integer(p.getQuantity()).toString() + "\n";
        }
        return out;
    }

    public String header(String title, Date date) {
        StringBuffer sb = new StringBuffer();
        sb.append("== ");
        sb.append(title.toUpperCase());
        sb.append(" (");
        sb.append(DATE_FORMAT.format(date));
        sb.append(") ==");
        return sb.toString();
    }

    public String categorySummary(List products) {
        String out = "";
        java.util.HashMap counts = new java.util.HashMap();
        for (int i = 0; i < products.size(); i++) {
            Product p = (Product) products.get(i);
            Integer c = (Integer) counts.get(p.getCategory());
            if (c == null) {
                counts.put(p.getCategory(), new Integer(1));
            } else {
                counts.put(p.getCategory(), new Integer(c.intValue() + 1));
            }
        }
        java.util.TreeMap sorted = new java.util.TreeMap(counts);
        Iterator it = sorted.keySet().iterator();
        while (it.hasNext()) {
            String key = (String) it.next();
            out += key + "=" + sorted.get(key);
            if (it.hasNext()) {
                out += ", ";
            }
        }
        return out;
    }
}
