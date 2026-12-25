<?php

declare(strict_types=1);

namespace Drupal\infinito_sso\Hook;

use Drupal\Core\Entity\EntityTypeManagerInterface;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Hook\Attribute\Hook;
use Drupal\Core\StringTranslation\TranslatableMarkup;
use Drupal\infinito_sso\Policy;
use Drupal\openid_connect\OpenIDConnectAuthmap;
use Drupal\user\LogoutFinalizer;
use Drupal\user\UserInterface;
use Symfony\Component\DependencyInjection\Attribute\Autowire;
use Symfony\Component\HttpFoundation\RequestStack;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;

final class AccountHooks
{
    private const LOCAL_ADMINISTRATOR = 1;

    private ?UserInterface $signingIn = null;

    public function __construct(
        #[Autowire(service: 'openid_connect.authmap')]
        private readonly OpenIDConnectAuthmap $authmap,
        private readonly EntityTypeManagerInterface $entityTypeManager,
        private readonly LogoutFinalizer $logoutFinalizer,
        private readonly RequestStack $requestStack,
    ) {
    }

    #[Hook('openid_connect_pre_authorize')]
    /**
     * @param UserInterface|false $account Account linked to the person, false before the first sign-in.
     * @param array<string, mixed> $context Sign-in context of openid_connect.
     *
     * @return UserInterface|bool The local administrator for its owner, false to refuse, true to go on.
     */
    public function guardAdministrator(UserInterface|bool $account, array $context): UserInterface|bool
    {
        $policy = Policy::active();
        if ($policy === null) {
            return false;
        }

        $owner = $policy->isAdministrator($context['userinfo']);
        if ($account instanceof UserInterface) {
            return $owner || !self::isLocalAdministrator($account);
        }
        if (!$owner) {
            return true;
        }

        $administrator = $this->entityTypeManager->getStorage('user')->load(self::LOCAL_ADMINISTRATOR);
        $this->authmap->createAssociation($administrator, $context['plugin_id'], $context['sub']);

        return $administrator;
    }

    #[Hook('openid_connect_userinfo_save')]
    /**
     * @param array<string, mixed> $context Sign-in context of openid_connect.
     */
    public function assignRoles(UserInterface $account, array $context): void
    {
        $policy = Policy::active();
        if ($policy === null || self::isLocalAdministrator($account)) {
            return;
        }

        $this->signingIn = $account;
        foreach ($policy->roles($context['userinfo']) as $role => $held) {
            $held ? $account->addRole($role) : $account->removeRole($role);
        }
    }

    #[Hook('user_login')]
    public function refuseLocalLogin(UserInterface $account): void
    {
        if ($this->policyFor($account) === null) {
            return;
        }

        $this->requestStack->getSession()->clear();
        $this->logoutFinalizer->finalizeLogout();

        throw new AccessDeniedHttpException("{$account->getAccountName()} signs in through the provider only.");
    }

    #[Hook('form_openid_connect_login_form_alter')]
    /**
     * @param array<string, mixed> $form The sign-in form of openid_connect.
     */
    public function labelLogin(array &$form): void
    {
        $policy = Policy::active();
        if ($policy !== null) {
            $form['openid_connect_client_generic_login']['#value'] = $policy->loginLabel;
        }
    }

    #[Hook('openid_connect_client_info_alter')]
    /**
     * @param array<string, array<string, mixed>> $clients Client plugins of openid_connect.
     */
    public function nameProvider(array &$clients): void
    {
        $clients['generic']['label'] = 'Keycloak';
    }

    #[Hook('menu_local_tasks_alter')]
    /**
     * @param array{tabs: array<int, array<string, mixed>>} $data Tabs of the page.
     */
    public function hideReset(array &$data): void
    {
        if (Policy::active()?->localForm === false) {
            unset($data['tabs'][0]['user.pass']);
        }
    }

    #[Hook('user_presave')]
    public function keepRoles(UserInterface $account): void
    {
        $policy = $this->policyFor($account);
        if ($policy === null) {
            return;
        }

        foreach ($policy->groupRoles as $role) {
            $account->getOriginal()->hasRole($role) ? $account->addRole($role) : $account->removeRole($role);
        }
    }

    #[Hook('form_user_form_alter')]
    /**
     * @param array<string, mixed> $form The account form.
     */
    public function lockAccount(array &$form, FormStateInterface $formState): void
    {
        $policy = $this->policyFor($formState->getFormObject()->getEntity());
        if ($policy === null) {
            return;
        }

        $form['account']['pass']['#description'] = new TranslatableMarkup(
            'This person signs in through Keycloak. Drupal refuses a password that is set here.',
        );
        foreach ($policy->groupRoles as $role) {
            $form['account']['roles'][$role] = [
                '#attributes' => ['data-infinito-sso-locked' => ''],
                '#description' => new TranslatableMarkup('A group in Keycloak gives this role. Change it there.'),
                '#disabled' => true,
            ];
        }
    }

    /**
     * @return Policy|null The policy, null for an account that signs in right now or that no group rules.
     */
    private function policyFor(UserInterface $account): ?Policy
    {
        $policy = Policy::active();
        $ruled = $policy !== null
            && $account !== $this->signingIn
            && !$account->isNew()
            && !self::isLocalAdministrator($account)
            && $this->authmap->getConnectedAccounts($account) !== [];

        return $ruled ? $policy : null;
    }

    private static function isLocalAdministrator(UserInterface $account): bool
    {
        return (int) $account->id() === self::LOCAL_ADMINISTRATOR;
    }
}
