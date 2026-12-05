TYPE=VIEW
query=select `bukuma_cacao`.`items`.`id` AS `id`,`bukuma_cacao`.`items`.`name` AS `name`,`bukuma_cacao`.`items`.`category` AS `category`,`bukuma_cacao`.`items`.`unit` AS `unit`,`bukuma_cacao`.`items`.`stock` AS `stock`,`bukuma_cacao`.`items`.`reorder_level` AS `reorder_level` from `bukuma_cacao`.`items` where `bukuma_cacao`.`items`.`active` = 1 and `bukuma_cacao`.`items`.`stock` <= `bukuma_cacao`.`items`.`reorder_level`
md5=37bcfda2cf72a933d7e946395b0cbbbf
updatable=1
algorithm=0
definer_user=root
definer_host=localhost
suid=2
with_check_option=0
timestamp=0001793458555929272
create-version=2
source=SELECT id, name, category, unit, stock, reorder_level FROM items WHERE active=1 AND stock <= reorder_level
client_cs_name=utf8mb4
connection_cl_name=utf8mb4_unicode_ci
view_body_utf8=select `bukuma_cacao`.`items`.`id` AS `id`,`bukuma_cacao`.`items`.`name` AS `name`,`bukuma_cacao`.`items`.`category` AS `category`,`bukuma_cacao`.`items`.`unit` AS `unit`,`bukuma_cacao`.`items`.`stock` AS `stock`,`bukuma_cacao`.`items`.`reorder_level` AS `reorder_level` from `bukuma_cacao`.`items` where `bukuma_cacao`.`items`.`active` = 1 and `bukuma_cacao`.`items`.`stock` <= `bukuma_cacao`.`items`.`reorder_level`
mariadb-version=100432
