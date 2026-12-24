<?php
// nocheck: mirrored-unit-test - runs through drush php:script inside a booted Drupal and rewrites the live user 1; tests/e2e/playwright/test-login-methods.js signs in with the account it writes

declare(strict_types=1);

use Drupal\user\Entity\User;

$wanted = json_decode(stream_get_contents(STDIN), true, flags: JSON_THROW_ON_ERROR);
$account = User::load(1);
$namesakes = \Drupal::entityTypeManager()->getStorage('user')->loadByProperties(['name' => $wanted['name']]);
if (array_diff_key($namesakes, [1 => $account]) !== []) {
    throw new RuntimeException("Another account has the name {$wanted['name']}. Delete it in Drupal, then deploy again.");
}
if ($account->getAccountName() !== $wanted['name']) {
    \Drupal::service('openid_connect.authmap')->deleteAssociation($account->id());
}

$matches = $account->getAccountName() === $wanted['name']
    && $account->getEmail() === $wanted['mail']
    && $account->isActive()
    && \Drupal::service('password')->check($wanted['password'], $account->getPassword());

if (!$matches) {
    $account->setUsername($wanted['name'])
        ->setEmail($wanted['mail'])
        ->activate()
        ->setPassword($wanted['password'])
        ->save();
}

echo $matches ? 'current' : 'changed', PHP_EOL;
