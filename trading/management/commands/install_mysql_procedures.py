from django.core.management.base import BaseCommand, CommandError
from django.db import connection


SP_BUY_ITEM_SQL = r"""
CREATE PROCEDURE sp_buy_item(
    IN p_buyer_id BIGINT,
    IN p_item_id BIGINT,
    IN p_quantity INT,
    OUT o_transaction_id BIGINT
)
BEGIN
    DECLARE v_seller_id BIGINT;
    DECLARE v_current_qty INT;
    DECLARE v_status VARCHAR(10);
    DECLARE v_item_status VARCHAR(10);

    IF p_quantity IS NULL OR p_quantity <= 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'quantity_must_be_gt_0';
    END IF;

    SELECT seller_id, quantity, status
    INTO v_seller_id, v_current_qty, v_item_status
    FROM trading_item
    WHERE id = p_item_id
    FOR UPDATE;

    IF v_seller_id IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'item_not_found';
    END IF;

    IF v_seller_id = p_buyer_id THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'cannot_buy_own_item';
    END IF;

    IF v_item_status <> 'on_shelf' OR v_current_qty <= 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'item_not_available';
    END IF;

    IF p_quantity > v_current_qty THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'insufficient_stock';
    END IF;

    UPDATE trading_item
    SET quantity = quantity - p_quantity,
        status = IF(quantity - p_quantity = 0, 'sold', status)
    WHERE id = p_item_id;

    SET v_status = 'pending';

    INSERT INTO trading_transaction(
        buyer_id, seller_id, item_id,
        quantity, transaction_type, status,
        created_at, updated_at
    ) VALUES (
        p_buyer_id, v_seller_id, p_item_id,
        p_quantity, 'buy', v_status,
        NOW(), NOW()
    );

    SET o_transaction_id = LAST_INSERT_ID();
END
"""


class Command(BaseCommand):
    help = "Install MySQL stored procedures used by this project (MySQL only)."

    def handle(self, *args, **options):
        if connection.vendor != "mysql":
            raise CommandError(f"Current DB vendor is '{connection.vendor}', expected 'mysql'.")

        with connection.cursor() as cursor:
            cursor.execute("DROP PROCEDURE IF EXISTS sp_buy_item")
            cursor.execute(SP_BUY_ITEM_SQL)

        self.stdout.write(self.style.SUCCESS("Installed stored procedure: sp_buy_item"))
