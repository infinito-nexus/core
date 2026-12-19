<?php
// nocheck: mirrored-unit-test - the observer table Moodle's event manager reads; it holds no code path to call, and tests/lint/roles/web-app-moodle/test_event_observers_resolve.py resolves every callback
defined('MOODLE_INTERNAL') || die();

$observers = [
    [
        'eventname' => '\core\event\user_loggedin',
        'callback' => '\local_mfaenforce\observer::user_loggedin',
    ],
];
