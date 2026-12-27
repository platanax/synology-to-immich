-- Export of Synology Photos albums (read-only).
-- On the NAS, over SSH:
--   sudo -u postgres psql -d synofoto -At -f export_synology.sql > ~/albums_synology.json
select json_agg(t) from (
  select a.id as album_id, a.name as album, pa.name as proprietaire,
         pf.name as espace, f.name as dossier, u.filename as fichier
  from normal_album a
  join user_info pa on pa.id = a.id_user
  join many_item_has_many_normal_album m on m.id_normal_album = a.id
  join unit u on u.id_item = m.id_item and u.is_major
  join folder f on f.id = u.id_folder
  join user_info pf on pf.id = u.id_user
  order by a.id, f.name, u.filename
) t;
