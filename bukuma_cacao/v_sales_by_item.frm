TYPE=VIEW
query=select cast(`o`.`completed_at` as date) AS `sale_date`,`i`.`id` AS `item_id`,`i`.`name` AS `name`,sum(`oi`.`qty`) AS `qty_sold`,sum(`oi`.`qty` * `oi`.`price`) AS `revenue`,sum(`oi`.`qty` * (`oi`.`price` - `i`.`cost`)) AS `gross_profit` from ((`bukuma_cacao`.`order_items` `oi` join `bukuma_cacao`.`orders` `o` on(`o`.`id` = `oi`.`order_id`)) join `bukuma_cacao`.`items` `i` on(`i`.`id` = `oi`.`item_id`)) where `o`.`status` = \'completed\' group by cast(`o`.`completed_at` as date),`i`.`id`,`i`.`name`
md5=b75175a1375720dafd165e6b6aaa03a8
updatable=0
algorithm=0
definer_user=root
definer_host=localhost
suid=2
with_check_option=0
timestamp=0001793458556094376
create-version=2
source=SELECT DATE(o.completed_at) AS sale_date, i.id AS item_id, i.name,\n         SUM(oi.qty) AS qty_sold, SUM(oi.qty*oi.price) AS revenue, SUM(oi.qty*(oi.price-i.cost)) AS gross_profit\n  FROM order_items oi JOIN orders o ON o.id=oi.order_id JOIN items i ON i.id=oi.item_id\n  WHERE o.status=\'completed\' GROUP BY DATE(o.completed_at), i.id, i.name
client_cs_name=utf8mb4
connection_cl_name=utf8mb4_unicode_ci
view_body_utf8=select cast(`o`.`completed_at` as date) AS `sale_date`,`i`.`id` AS `item_id`,`i`.`name` AS `name`,sum(`oi`.`qty`) AS `qty_sold`,sum(`oi`.`qty` * `oi`.`price`) AS `revenue`,sum(`oi`.`qty` * (`oi`.`price` - `i`.`cost`)) AS `gross_profit` from ((`bukuma_cacao`.`order_items` `oi` join `bukuma_cacao`.`orders` `o` on(`o`.`id` = `oi`.`order_id`)) join `bukuma_cacao`.`items` `i` on(`i`.`id` = `oi`.`item_id`)) where `o`.`status` = \'completed\' group by cast(`o`.`completed_at` as date),`i`.`id`,`i`.`name`
mariadb-version=100432
