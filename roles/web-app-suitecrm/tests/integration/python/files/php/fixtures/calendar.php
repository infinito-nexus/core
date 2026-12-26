<?php

namespace Symfony\Component\EventDispatcher {
    interface EventSubscriberInterface
    {
    }
}

namespace App\Extension\Iam\backend\Security {
    function headers_list(): array
    {
        return $GLOBALS['headers'] ?? [];
    }
}

namespace {
    chdir(getenv('SUITECRM_APP_DIR') . '/public/legacy');
    define('sugarEntry', true);
    $_SERVER['PHP_SELF'] = 'vcal_server.php';
    $_SERVER['SCRIPT_NAME'] = '/legacy/vcal_server.php';
    $_SERVER['REMOTE_ADDR'] = '203.0.113.7';
    $_SERVER['PHP_AUTH_USER'] = 'alice';
    $_SERVER['PHP_AUTH_PW'] = 'made-up';
    require 'include/entryPoint.php';

    final class HTTP_WebDAV_Server_vCal
    {
        public function check_auth(string $password): bool
        {
            return $password === 'made-up';
        }
    }

    if ((new HTTP_WebDAV_Server_vCal())->check_auth($_SERVER['PHP_AUTH_PW'])) {
        echo 'calendar';
    } else {
        $GLOBALS['headers'] = ['X-WebDAV-Status: 403 Forbidden'];
    }
    (new LogicHook())->call('', 'server_round_trip');
}
