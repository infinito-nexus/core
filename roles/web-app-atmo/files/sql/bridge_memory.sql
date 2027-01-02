SELECT
    json_object(
        'at', coalesce((SELECT heartbeat.at FROM heartbeat), 0),
        'pairs', json(
            (
                SELECT json_group_array(json(known_pair.pair))
                FROM (
                    SELECT
                        json_object(
                            'kind', 'event',
                            'left', mirror.at_uri,
                            'right', mirror.mobilizon_event_id,
                            'known', json_object('cid', mirror.at_cid)
                        ) AS pair
                    FROM mirror
                    UNION ALL
                    SELECT
                        json_object(
                            'kind', 'repository',
                            'left', repo_rev.did,
                            'right', repo_rev.did,
                            'known', json_object('rev', repo_rev.rev)
                        ) AS pair
                    FROM repo_rev
                ) AS known_pair
            )
        ),
        'values', json_array()
    ) AS memory;
