<?php

declare(strict_types=1);

namespace Drupal\infinito_sso;

use Drupal\Core\Site\Settings;

final readonly class Policy
{
    /**
     * @param string $administrator Name of the local administrator account.
     * @param string $administratorGroup Group path that may use the local administrator.
     * @param array<string, string> $groupRoles Group path to Drupal role id.
     * @param string $groupsClaim Claim that lists the group paths of a person.
     * @param bool $localForm Whether the sign-in page offers the form of Drupal beside the provider.
     * @param string $loginLabel Text of the button that starts the sign-in.
     * @param string $logoutUrl End-session endpoint of the provider.
     * @param string $usernameClaim Claim that holds the sign-in name.
     */
    public function __construct(
        public string $administrator,
        public string $administratorGroup,
        public array $groupRoles,
        public string $groupsClaim,
        public bool $localForm,
        public string $loginLabel,
        public string $logoutUrl,
        public string $usernameClaim,
    ) {
    }

    public static function active(): ?self
    {
        $settings = Settings::get('infinito_sso');

        return $settings === null ? null : new self(...$settings);
    }

    /**
     * @param array<string, mixed> $userinfo Claims of the person who signs in.
     *
     * @return array<string, bool> Managed role id to whether the person holds it.
     */
    public function roles(array $userinfo): array
    {
        $roles = array_fill_keys(array_values($this->groupRoles), false);
        foreach ($this->groups($userinfo) as $group) {
            if (isset($this->groupRoles[$group])) {
                $roles[$this->groupRoles[$group]] = true;
            }
        }

        return $roles;
    }

    /**
     * @param array<string, mixed> $userinfo Claims of the person who signs in.
     */
    public function isAdministrator(array $userinfo): bool
    {
        return ($userinfo[$this->usernameClaim] ?? null) === $this->administrator
            && in_array($this->administratorGroup, $this->groups($userinfo), true);
    }

    /**
     * @param array<string, mixed> $userinfo Claims of the person who signs in.
     *
     * @return list<string>
     */
    private function groups(array $userinfo): array
    {
        $groups = $userinfo[$this->groupsClaim] ?? [];

        return is_array($groups) ? array_values(array_filter($groups, is_string(...))) : [];
    }
}
