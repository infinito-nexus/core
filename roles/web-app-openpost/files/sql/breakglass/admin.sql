UPDATE users
   SET is_admin = TRUE
 WHERE id = %(user_id)s
   AND NOT EXISTS (
       SELECT 1
         FROM user_identities
        WHERE user_identities.user_id = users.id
   );
