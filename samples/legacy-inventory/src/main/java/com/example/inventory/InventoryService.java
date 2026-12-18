package com.example.inventory;

import java.util.Enumeration;
import java.util.Hashtable;
import java.util.Iterator;
import java.util.List;
import java.util.Vector;

/**
 * Keeps track of stock. Written for Java 1.4 and never updated.
 */
public class InventoryService {

    private Hashtable products = new Hashtable();

    public synchronized void addProduct(Product p) {
        if (p == null) {
            throw new IllegalArgumentException("product must not be null");
        }
        products.put(p.getSku(), p);
    }

    public synchronized Product findBySku(String sku) {
        return (Product) products.get(sku);
    }

    public synchronized List findByCategory(String category) {
        Vector result = new Vector();
        Enumeration e = products.elements();
        while (e.hasMoreElements()) {
            Product p = (Product) e.nextElement();
            if (p.getCategory() != null && p.getCategory().equals(category)) {
                result.addElement(p);
            }
        }
        return result;
    }

    public synchronized List lowStock(int threshold) {
        Vector result = new Vector();
        Iterator it = products.values().iterator();
        while (it.hasNext()) {
            Product p = (Product) it.next();
            if (p.getQuantity() < threshold) {
                result.add(p);
            }
        }
        // bubble sort by quantity, ascending, then by sku
        for (int i = 0; i < result.size(); i++) {
            for (int j = 0; j < result.size() - 1 - i; j++) {
                Product a = (Product) result.get(j);
                Product b = (Product) result.get(j + 1);
                boolean swap = false;
                if (a.getQuantity() > b.getQuantity()) {
                    swap = true;
                } else if (a.getQuantity() == b.getQuantity()) {
                    if (a.getSku().compareTo(b.getSku()) > 0) {
                        swap = true;
                    }
                }
                if (swap) {
                    result.set(j, b);
                    result.set(j + 1, a);
                }
            }
        }
        return result;
    }

    public synchronized double totalStockValue() {
        double total = 0;
        Iterator it = products.values().iterator();
        while (it.hasNext()) {
            Product p = (Product) it.next();
            total = total + new Double(p.getPrice() * p.getQuantity()).doubleValue();
        }
        return total;
    }

    public synchronized boolean removeStock(String sku, int amount) {
        Product p = (Product) products.get(sku);
        if (p != null) {
            if (amount > 0) {
                if (p.getQuantity() >= amount) {
                    p.setQuantity(p.getQuantity() - amount);
                    return true;
                } else {
                    return false;
                }
            } else {
                throw new IllegalArgumentException("amount must be positive");
            }
        } else {
            return false;
        }
    }

    public synchronized int size() {
        return products.size();
    }
}
