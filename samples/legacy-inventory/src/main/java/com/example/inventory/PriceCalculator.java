package com.example.inventory;

public class PriceCalculator {

    /**
     * Returns the price of an order line after discount and VAT, rounded to cents.
     * customerType: "RETAIL", "WHOLESALE", "EMPLOYEE"; anything else is treated as RETAIL.
     */
    public double linePrice(Product p, int qty, String customerType, boolean reducedVat) {
        double base = p.getPrice() * qty;
        double discount = 0;
        if (customerType != null && customerType.equals("WHOLESALE")) {
            if (qty >= 100) {
                discount = base * 0.15;
            } else if (qty >= 50) {
                discount = base * 0.10;
            } else if (qty >= 10) {
                discount = base * 0.05;
            } else {
                discount = 0;
            }
        } else if (customerType != null && customerType.equals("EMPLOYEE")) {
            discount = base * 0.20;
            if (discount > 200) {
                discount = 200;
            }
        } else {
            if (qty >= 10) {
                discount = base * 0.02;
            } else {
                discount = 0;
            }
        }
        double net = base - discount;
        double gross;
        if (reducedVat) {
            gross = net * 1.07;
        } else {
            gross = net * 1.19;
        }
        return Math.round(gross * 100) / 100.0;
    }
}
