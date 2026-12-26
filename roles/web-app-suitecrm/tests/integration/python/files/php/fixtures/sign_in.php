<?php

namespace Symfony\Component\EventDispatcher {
    interface EventSubscriberInterface
    {
    }
}

namespace {
    chdir(getenv('SUITECRM_APP_DIR') . '/public/legacy');
    define('sugarEntry', true);
    $_SERVER['PHP_SELF'] = 'index.php';
    $_SERVER['SCRIPT_NAME'] = '/legacy/index.php';
    $_SERVER['REMOTE_ADDR'] = '203.0.113.7';
    require 'include/entryPoint.php';

    $hooks = new LogicHook();
    $hooks->call('Users', 'before_login');
    $_SESSION['login_user_name'] = 'alice';
    $hooks->call('Users', 'login_failed');
    $hooks->call('', 'server_round_trip');
    unset($_SESSION['login_user_name']);
    $GLOBALS['current_user'] = (object) ['user_name' => 'bruno', 'fetched_row' => ['is_totp_enabled' => null]];
    $hooks->call('Users', 'before_login');
    $hooks->call('Users', 'after_retrieve', $GLOBALS['current_user']);
    if (empty($GLOBALS['login_error'])) {
        $hooks->call('Users', 'after_login');
        echo 'signed in';
    }
    $hooks->call('', 'server_round_trip');
}
