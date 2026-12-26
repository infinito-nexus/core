<?php
/**
 * Plugin Name: Infinito.Nexus Sign-in Log
 * Description: Writes every accepted and every refused sign-in as one JSON line to the container log, with the address of the visitor and the account tried.
 */

if (!defined('ABSPATH')) {
    exit;
}

const INFINITO_SIGNIN_LOG_USER_BYTES = 100;

/**
 * @param string $event `signin_succeeded` or `signin_failed`
 * @param string $user  account name
 */
function infinito_signin_log(string $event, string $user): void
{
    $address = filter_var($_SERVER['HTTP_X_REAL_IP'] ?? '', FILTER_VALIDATE_IP)
        ?: ($_SERVER['REMOTE_ADDR'] ?? '');
    file_put_contents('php://stderr', json_encode([
        'event' => $event,
        'user' => substr($user, 0, INFINITO_SIGNIN_LOG_USER_BYTES),
        'srcip' => $address,
    ], JSON_INVALID_UTF8_SUBSTITUTE | JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES) . "\n");
}

/**
 * @param string $name what the visitor typed as the user name
 */
function infinito_signin_log_refused(string $name): void
{
    $user = get_user_by('login', $name) ?: get_user_by('email', $name);
    infinito_signin_log('signin_failed', $user ? $user->user_login : $name);
}

add_action('wp_login', static function (string $user): void {
    infinito_signin_log('signin_succeeded', $user);
});

add_filter('authenticate', static function (mixed $user): mixed {
    if (defined('XMLRPC_REQUEST') && $user instanceof WP_User) {
        infinito_signin_log('signin_succeeded', $user->user_login);
    }

    return $user;
}, PHP_INT_MAX);

add_action('wp_login_failed', 'infinito_signin_log_refused');

add_action('application_password_failed_authentication', static function (): void {
    if (!doing_filter('authenticate')) {
        infinito_signin_log_refused($_SERVER['PHP_AUTH_USER'] ?? '');
    }
});
