<?php

declare(strict_types=1);

namespace Infinito\Tests\Roles\WebAppNextcloud\Sync;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use RuntimeException;

use function Infinito\Nextcloud\Sync\converge;

require_once dirname(__DIR__, 7) . '/roles/web-app-nextcloud/files/php/sync/ensure_account.php';

final class Account
{
    public string $quota = 'default';

    public function __construct(public string $displayName, public string $password, public string $backend = 'Database')
    {
    }

    public function getBackendClassName(): string
    {
        return $this->backend;
    }

    public function getDisplayName(): string
    {
        return $this->displayName;
    }

    public function setDisplayName(string $name): void
    {
        $this->displayName = $name;
    }

    public function getQuota(): string
    {
        return $this->quota;
    }

    public function setQuota(string $quota): void
    {
        $this->quota = $quota;
    }
}

final class Accounts
{
    public array $held = [];
    public bool $creates = true;

    public function get(string $uid): ?Account
    {
        return $this->held[$uid] ?? null;
    }

    public function createUser(string $uid, string $password): Account|false
    {
        return $this->creates ? $this->held[$uid] = new Account($uid, $password) : false;
    }
}

final class Token
{
    public function __construct(public int $id, public string $uid, public string $name, public string $value)
    {
    }

    public function getId(): int
    {
        return $this->id;
    }

    public function getName(): string
    {
        return $this->name;
    }

    public function getUID(): string
    {
        return $this->uid;
    }
}

final class Settings
{
    public array $held = [];

    public function getUserValue(string $uid, string $app, string $key, string $default): string
    {
        return $this->held[$uid][$app][$key] ?? $default;
    }

    public function setUserValue(string $uid, string $app, string $key, string $value): void
    {
        $this->held[$uid][$app][$key] = $value;
    }
}

final class Tokens
{
    public array $held = [];
    private int $last = 0;

    /** @return list<Token> */
    public function getTokenByUser(string $uid): array
    {
        return array_values(array_filter($this->held, static fn (Token $token): bool => $token->uid === $uid));
    }

    public function getToken(string $value): Token
    {
        foreach ($this->held as $token) {
            if ($token->value === $value) {
                return $token;
            }
        }

        throw new RuntimeException('Token does not exist');
    }

    public function invalidateTokenById(string $uid, int $id): void
    {
        $this->held = array_values(array_filter($this->held, static fn (Token $token): bool => $token->uid !== $uid || $token->id !== $id));
    }

    public function generateToken(string $value, string $uid, string $login, ?string $password, string $name, int $type): Token
    {
        return $this->held[] = new Token($this->last += 1, $uid, $name, $value);
    }

    /** @return list<array{string, string}> */
    public function shown(): array
    {
        return array_map(static fn (Token $token): array => [$token->name, $token->value], $this->held);
    }
}

final class EnsureAccountTest extends TestCase
{
    private const ORDER = ['uid' => 'sync-bot', 'displayName' => 'Sync', 'token' => ['name' => 'sync-bot', 'value' => 'secret']];

    private Accounts $accounts;
    private Tokens $tokens;
    private Settings $settings;

    protected function setUp(): void
    {
        $this->accounts = new Accounts();
        $this->tokens = new Tokens();
        $this->settings = new Settings();
    }

    private function converge(array $order = self::ORDER): bool
    {
        return converge($this->accounts, $this->tokens, $this->settings, static fn (): string => 'nobody knows', $order);
    }

    public function testANewAccountHasNoRoomForFilesAndOneAppPassword(): void
    {
        $this->assertTrue($this->converge());

        $account = $this->accounts->held['sync-bot'];
        $this->assertSame(['Sync', 'nobody knows', '0 B'], [$account->displayName, $account->password, $account->quota]);
        $this->assertSame([['sync-bot', 'secret']], $this->tokens->shown());
    }

    public function testASecondRunChangesNothing(): void
    {
        $this->converge();
        $before = [$this->tokens->held, clone $this->accounts->held['sync-bot']];

        $this->assertFalse($this->converge());
        $this->assertEquals($before, [$this->tokens->held, $this->accounts->held['sync-bot']]);
    }

    public function testANewValueReplacesTheAppPasswordOfThatName(): void
    {
        $this->converge();
        $this->tokens->generateToken('by hand', 'sync-bot', 'sync-bot', null, 'other', 1);

        $this->assertTrue($this->converge(['token' => ['name' => 'sync-bot', 'value' => 'fresh']] + self::ORDER));
        $this->assertSame([['other', 'by hand'], ['sync-bot', 'fresh']], $this->tokens->shown());
    }

    public function testASecondAppPasswordOfThatNameIsTakenAway(): void
    {
        $this->converge();
        $this->tokens->generateToken('slipped in', 'sync-bot', 'sync-bot', null, 'sync-bot', 1);

        $this->assertTrue($this->converge());
        $this->assertSame([['sync-bot', 'secret']], $this->tokens->shown());
    }

    public function testRoomForFilesGivenByHandIsTakenBack(): void
    {
        $this->converge();
        $this->accounts->held['sync-bot']->quota = '5 GB';

        $this->assertTrue($this->converge());
        $this->assertSame('0 B', $this->accounts->held['sync-bot']->quota);
    }

    #[DataProvider('backends')]
    public function testTheAccountOfAPersonIsNeverTakenOver(string $backend): void
    {
        $this->accounts->held['sync-bot'] = new Account('Dora', 'their own', $backend);
        $this->tokens->generateToken('theirs', 'sync-bot', 'sync-bot', null, 'sync-bot', 1);

        try {
            $this->converge();
            $this->fail('the account was taken over');
        } catch (RuntimeException $error) {
            $this->assertStringContainsString('the account sync-bot belongs to a person', $error->getMessage());
        }

        $account = $this->accounts->held['sync-bot'];
        $this->assertSame(['Dora', 'default'], [$account->displayName, $account->quota]);
        $this->assertSame([['sync-bot', 'theirs']], $this->tokens->shown());
        $this->assertSame([], $this->settings->held);
    }

    /** @return array<string, array{string}> */
    public static function backends(): array
    {
        return ['of the directory' => ['LDAP'], 'of Nextcloud itself' => ['Database']];
    }

    public function testTheAppPasswordOfAnotherAccountIsNoProof(): void
    {
        $this->accounts->held['sync-bot'] = new Account('Dora', 'their own');
        $this->tokens->generateToken('secret', 'somebody', 'somebody', null, 'sync-bot', 1);
        $this->expectExceptionMessage('the account sync-bot belongs to a person');

        $this->converge();
    }

    public function testAnAccountFromBeforeIsKnownByItsAppPasswordAndLaterWithoutIt(): void
    {
        $this->converge();
        $this->settings->held = [];

        $this->assertTrue($this->converge());
        $this->assertFalse($this->converge());
        $this->assertTrue($this->converge(['token' => ['name' => 'sync-bot', 'value' => 'fresh']] + self::ORDER));
        $this->assertSame([['sync-bot', 'fresh']], $this->tokens->shown());
    }

    public function testARefusedAccountStopsTheRun(): void
    {
        $this->accounts->creates = false;
        $this->expectExceptionMessage('Nextcloud did not create the account sync-bot');

        $this->converge();
    }
}
