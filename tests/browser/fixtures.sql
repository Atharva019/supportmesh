UPDATE orders SET total_paise = 640005 WHERE id = 'O-5002';
UPDATE order_items SET price_paise = 640005 WHERE order_id = 'O-5002';
INSERT INTO tickets (id, customer_id, message, status, created_at)
SELECT 'T-browser-history-' || n, 'C-1001', 'Prior browser fixture ' || n,
       'resolved', now() - n * interval '1 minute'
FROM generate_series(1, 26) AS n;
