<?php

namespace Infinito\SnipeItLoginRbac;

use Illuminate\Auth\Events\Failed;
use Illuminate\Auth\Events\Login;
use Illuminate\Support\Facades\Log;
use Illuminate\Support\ServiceProvider;

final class LoginRbacServiceProvider extends ServiceProvider
{
    private const USERNAME_LENGTH = 128;

    public function boot(): void
    {
        $events = $this->app->make('events');
        $events->listen(Login::class, SyncRolesOnLogin::class);
        $events->listen(Failed::class, function (Failed $event): void {
            $username = mb_substr(mb_scrub((string) $event->credentials['username'], 'UTF-8'), 0, self::USERNAME_LENGTH, 'UTF-8');
            Log::warning('Refused sign-in', [
                'address' => $this->app->make('request')->server('REMOTE_ADDR'),
                'user' => preg_replace('/[\p{C}\p{Zl}\p{Zp}]/u', '?', $username),
            ]);
        });
    }
}
