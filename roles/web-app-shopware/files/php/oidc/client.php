<?php
/**
 * Required env, supplied by the calling task via `container exec -e KEY`:
 *   SHOPWARE_API_BASE   base URL of the Shopware API as seen from the container
 *   ADMIN_USER          admin username for the password grant and the link
 *   ADMIN_PASSWORD      admin password for the password grant
 *   OIDC_ADMIN_SUBJECT  Keycloak user id of that admin, the sub claim its sign-in carries
 *   OIDC_AUTH_SERVER    Keycloak base URL the browser reaches
 *   OIDC_INTERNAL_BASE  Keycloak base URL the container reaches
 *   OIDC_REALM          Keycloak realm holding the client
 *   OIDC_CLIENT_ID      Keycloak client id
 *   OIDC_CLIENT_SECRET  Keycloak client secret
 *
 * Exit: 0 when every record is in place, 1 with the reason on stderr.
 */

declare(strict_types=1);

namespace Infinito\Shopware\Oidc;

use RuntimeException;
use Throwable;

const PROVIDER = 'open_id_connect';
const ROLE_ACTION = 'heptacomAdminOpenAuthRoleAssignment';
const CLIENT = 'heptacom-admin-open-auth-client';
const RULE = 'heptacom-admin-open-auth-client-rule';
const USER_KEY = 'heptacom-admin-open-auth-user-key';

interface Api
{
    /**
     * @param string $entity the admin API entity path
     * @param array<string, string> $filter field values every returned record equals
     *
     * @return list<array<string, mixed>> the matching records
     */
    public function search(string $entity, array $filter): array;

    /**
     * @param string $entity the admin API entity path
     * @param array<string, mixed> $payload the fields of the new record
     */
    public function create(string $entity, array $payload): void;

    /**
     * @param string $entity the admin API entity path
     * @param string $id the record to change
     * @param array<string, mixed> $payload the fields to write
     */
    public function update(string $entity, string $id, array $payload): void;

    /**
     * @param string $entity the admin API entity path
     * @param string $id the record to remove
     */
    public function delete(string $entity, string $id): void;
}

final class HttpApi implements Api
{
    public function __construct(private string $base, private ?string $token = null)
    {
    }

    public static function signIn(string $base, string $username, string $password): self
    {
        $token = (new self($base))->request('POST', '/api/oauth/token', [
            'client_id' => 'administration',
            'grant_type' => 'password',
            'username' => $username,
            'password' => $password,
        ])['access_token'] ?? null;

        if (!is_string($token) || $token === '') {
            throw new RuntimeException('the password grant returned no access_token');
        }

        return new self($base, $token);
    }

    public function search(string $entity, array $filter): array
    {
        return $this->request('GET', "/api/{$entity}?" . http_build_query(['filter' => $filter]))['data'] ?? [];
    }

    public function create(string $entity, array $payload): void
    {
        $this->request('POST', "/api/{$entity}", $payload);
    }

    public function update(string $entity, string $id, array $payload): void
    {
        $this->request('PATCH', "/api/{$entity}/{$id}", $payload);
    }

    public function delete(string $entity, string $id): void
    {
        $this->request('DELETE', "/api/{$entity}/{$id}");
    }

    /**
     * @param array<string, mixed>|null $payload the JSON body, null for none
     *
     * @return array<string, mixed> the decoded response body
     */
    private function request(string $method, string $path, ?array $payload = null): array
    {
        $headers = ['Accept: application/json'];
        if ($this->token !== null) {
            $headers[] = "Authorization: Bearer {$this->token}";
        }

        $handle = curl_init($this->base . $path);
        if ($payload !== null) {
            $headers[] = 'Content-Type: application/json';
            curl_setopt($handle, CURLOPT_POSTFIELDS, json_encode($payload, JSON_THROW_ON_ERROR));
        }
        curl_setopt_array($handle, [
            CURLOPT_CUSTOMREQUEST => $method,
            CURLOPT_HTTPHEADER => $headers,
            CURLOPT_RETURNTRANSFER => true,
            CURLOPT_CONNECTTIMEOUT => 10,
            CURLOPT_TIMEOUT => 60,
        ]);

        $body = curl_exec($handle);
        $status = curl_getinfo($handle, CURLINFO_RESPONSE_CODE);
        $error = curl_error($handle);
        curl_close($handle);

        if ($body === false) {
            throw new RuntimeException("{$method} {$path} failed: {$error}");
        }
        if ($status >= 400) {
            throw new RuntimeException("{$method} {$path} returned {$status}: {$body}");
        }

        return $body === '' ? [] : (json_decode($body, true) ?? []);
    }
}

/**
 * @param array<string, string> $filter field values that identify the record
 * @param array<string, mixed> $payload the fields the record must hold
 *
 * @return string the id of the created or updated record
 */
function upsert(Api $api, string $entity, array $filter, array $payload): string
{
    $id = $api->search($entity, $filter)[0]['id'] ?? null;

    if (is_string($id) && $id !== '') {
        $api->update($entity, $id, $payload);

        return $id;
    }

    $id = bin2hex(random_bytes(16));
    $api->create($entity, ['id' => $id] + $payload);

    return $id;
}

/**
 * @return string the id of the Keycloak client
 */
function ensureClient(
    Api $api,
    string $authServer,
    string $internalBase,
    string $realm,
    string $clientId,
    string $clientSecret
): string {
    $browserRealm = rtrim($authServer, '/') . '/realms/' . $realm;
    $internalRealm = rtrim($internalBase, '/') . '/realms/' . $realm;

    $id = upsert($api, CLIENT, ['provider' => PROVIDER], [
        'name' => 'Keycloak',
        'provider' => PROVIDER,
        'active' => true,
        'login' => true,
        'connect' => true,
        'storeUserToken' => true,
        'keepUserUpdated' => true,
        'config' => [
            'scopes' => [],
            'discoveryDocumentUrl' => '',
            'authorization_endpoint' => $browserRealm . '/protocol/openid-connect/auth',
            'token_endpoint' => $internalRealm . '/protocol/openid-connect/token',
            'userinfo_endpoint' => $internalRealm . '/protocol/openid-connect/userinfo',
            'clientId' => $clientId,
            'clientSecret' => $clientSecret,
        ],
    ]);

    upsert($api, RULE, ['clientId' => $id, 'actionName' => ROLE_ACTION], [
        'clientId' => $id,
        'actionName' => ROLE_ACTION,
        'actionConfig' => ['userBecomeAdmin' => true, 'unconditionalAdminAcknowledged' => true],
        'stopOnMatch' => true,
    ]);

    return $id;
}

/**
 * @param string $username the Shopware admin to link
 * @param string $subject the Keycloak user id, the sub claim of the admin's sign-in
 *
 * @return list<string> what changed, empty when the link was already in place
 */
function linkAdmin(Api $api, string $clientId, string $username, string $subject): array
{
    $adminId = $api->search('user', ['username' => $username])[0]['id'] ?? null;

    if (!is_string($adminId) || $adminId === '') {
        throw new RuntimeException("no Shopware user named {$username}");
    }

    $adminKeys = array_column($api->search(USER_KEY, ['clientId' => $clientId, 'userId' => $adminId]), 'primaryKey');

    if (array_diff($adminKeys, [$subject]) !== []) {
        throw new RuntimeException(
            "the Shopware admin {$username} is linked to another Keycloak user; disconnect it in the admin's profile, then deploy again"
        );
    }

    $changes = [];
    foreach ($api->search(USER_KEY, ['clientId' => $clientId, 'primaryKey' => $subject]) as $row) {
        if (($row['userId'] ?? null) !== $adminId) {
            $api->delete(USER_KEY, (string) $row['id']);
            $changes[] = "unlinked the Keycloak user of {$username} from user {$row['userId']}";
        }
    }

    if ($adminKeys === []) {
        $api->create(USER_KEY, ['clientId' => $clientId, 'userId' => $adminId, 'primaryKey' => $subject]);
        $changes[] = "linked {$username} to its Keycloak user";
    }

    return $changes;
}

function env(string $key): string
{
    $value = getenv($key);
    if ($value === false || $value === '') {
        throw new RuntimeException("missing env {$key}");
    }

    return $value;
}

function main(): int
{
    try {
        $api = HttpApi::signIn(rtrim(env('SHOPWARE_API_BASE'), '/'), env('ADMIN_USER'), env('ADMIN_PASSWORD'));
        $id = ensureClient(
            $api,
            env('OIDC_AUTH_SERVER'),
            env('OIDC_INTERNAL_BASE'),
            env('OIDC_REALM'),
            env('OIDC_CLIENT_ID'),
            env('OIDC_CLIENT_SECRET')
        );
        echo "client {$id}\n";
        foreach (linkAdmin($api, $id, env('ADMIN_USER'), env('OIDC_ADMIN_SUBJECT')) as $change) {
            echo "{$change}\n";
        }
    } catch (Throwable $error) {
        fwrite(STDERR, $error->getMessage() . "\n");

        return 1;
    }

    return 0;
}

if (!debug_backtrace()) {
    exit(main());
}
