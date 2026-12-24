<?php

declare(strict_types=1);

namespace Drupal\Core\Entity {
    interface EntityTypeManagerInterface
    {
        public function getStorage(string $type): object;
    }
}

namespace Drupal\Core\Form {
    interface FormStateInterface
    {
        public function getFormObject(): object;
    }
}

namespace Drupal\Core\Installer {
    final class InstallerKernel
    {
        public static bool $installing = false;

        public static function installationAttempted(): bool
        {
            return self::$installing;
        }
    }
}

namespace Drupal\Core\Site {
    final class Settings
    {
        public static array $values = [];

        public static function get(string $name): mixed
        {
            return self::$values[$name] ?? null;
        }
    }
}

namespace Drupal\Core\StringTranslation {
    final readonly class TranslatableMarkup
    {
        public function __construct(public string $text)
        {
        }
    }
}

namespace Drupal\Core {
    final class Url
    {
        public static function fromRoute(string $route): self
        {
            return new self();
        }

        public function setAbsolute(): self
        {
            return $this;
        }

        public function toString(bool $collect): self
        {
            return $this;
        }

        public function getGeneratedUrl(): string
        {
            return 'https://cms.example.invalid/';
        }
    }
}

namespace Drupal\openid_connect {
    final class OpenIDConnectAuthmap
    {
        public array $links = [];

        public function createAssociation(object $account, string $client, string $sub): void
        {
            $this->links[$account->getAccountName()][$client] = $sub;
        }

        public function getConnectedAccounts(object $account): array
        {
            return $this->links[$account->getAccountName()] ?? [];
        }
    }
}

namespace Drupal\user {
    interface UserInterface
    {
        public function getAccountName(): string;
    }

    final class LogoutFinalizer
    {
        public bool $ended = false;

        public function finalizeLogout(): void
        {
            $this->ended = true;
        }
    }
}
