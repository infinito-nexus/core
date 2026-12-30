UPDATE sync.item SET mailed_at = now() WHERE sync = $1 AND key = ANY($2::text[]) AND state = 'failed';
