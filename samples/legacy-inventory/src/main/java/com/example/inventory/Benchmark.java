package com.example.inventory;

import java.util.ArrayList;
import java.util.List;

/**
 * Small, repeatable workload used by the agent to compare runtime before and after a refactoring.
 * Prints one line: "BENCH_MS=<median milliseconds>".
 */
public class Benchmark {

    public static void main(String[] args) {
        int rounds = args.length > 0 ? Integer.parseInt(args[0]) : 7;
        for (int w = 0; w < 3; w++) {
            workload(); // warm-up so the JIT has compiled the hot paths
        }
        long[] times = new long[rounds];
        for (int r = 0; r < rounds; r++) {
            long start = System.nanoTime();
            workload();
            times[r] = System.nanoTime() - start;
        }
        java.util.Arrays.sort(times);
        System.out.println("BENCH_MS=" + (times[rounds / 2] / 1_000_000.0));
    }

    private static void workload() {
        InventoryService inv = new InventoryService();
        List<Product> all = new ArrayList<>();
        String[] cats = {"tools", "garden", "kitchen", "office", "toys"};
        for (int i = 0; i < 5_000; i++) {
            Product p = new Product(String.format("SKU-%05d", i), "Item " + i, cats[i % cats.length],
                    1 + (i % 97) * 0.5, i % 250);
            inv.addProduct(p);
            all.add(p);
        }
        inv.lowStock(60);
        inv.totalStockValue();
        ReportGenerator rg = new ReportGenerator();
        rg.csvReport(all);
        rg.categorySummary(all);
        PriceCalculator pc = new PriceCalculator();
        for (Product p : all) {
            pc.linePrice(p, p.getQuantity(), "WHOLESALE", false);
        }
    }
}
