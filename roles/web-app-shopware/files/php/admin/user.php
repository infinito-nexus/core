<?php
/**
 * Required env, supplied by the calling task via `container exec -e KEY`:
 *   ADMIN_USER        username of the admin user
 *   ADMIN_PASSWORD    password to set/enforce
 *   ADMIN_FIRST_NAME  firstName attribute for user:create
 *   ADMIN_LAST_NAME   lastName attribute for user:create
 *   ADMIN_EMAIL       email attribute for user:create
 */

/**
 * @param array<string, mixed> $parameters console input: the command name, its arguments and options
 */
function console(array $parameters): void
{
    static $application = null;

    guarded($parameters['command'], static function () use ($parameters, &$application): void {
        if ($application === null) {
            $application = new Symfony\Bundle\FrameworkBundle\Console\Application(container()->get('kernel'));
            $application->setAutoExit(false);
            $application->setCatchExceptions(false);
        }

        $input = new Symfony\Component\Console\Input\ArrayInput($parameters);
        $input->setInteractive(false);
        $status = $application->run($input, new Symfony\Component\Console\Output\StreamOutput(STDOUT));
        if ($status !== 0) {
            throw new RuntimeException("exit status {$status}");
        }
    });
}

$username = env('ADMIN_USER');

if (dal('search', 'user', ['username' => $username]) === []) {
    console([
        'command' => 'user:create',
        'username' => $username,
        '--admin' => true,
        '--password' => env('ADMIN_PASSWORD'),
        '--firstName' => env('ADMIN_FIRST_NAME'),
        '--lastName' => env('ADMIN_LAST_NAME'),
        '--email' => env('ADMIN_EMAIL'),
    ]);
}

console([
    'command' => 'user:change-password',
    'username' => $username,
    '--password' => env('ADMIN_PASSWORD'),
]);
