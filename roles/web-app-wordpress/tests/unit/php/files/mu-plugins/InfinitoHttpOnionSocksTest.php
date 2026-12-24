<?php

declare(strict_types=1);

use PHPUnit\Framework\TestCase;

final class InfinitoHttpOnionSocksTest extends TestCase
{
    private const PLUGIN = '/roles/web-app-wordpress/files/mu-plugins/infinito-http-onion-socks.php';

    private const ONION = 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.onion';

    private const CORE_CONNECT_LIMIT = 1;

    public static array $hooks = [];

    private $silentServer;

    private string $proxy;

    public static function setUpBeforeClass(): void
    {
        define('ABSPATH', '/');
        function add_action($hook, $callback, $priority = 10, $acceptedArgs = 1)
        {
            InfinitoHttpOnionSocksTest::$hooks[$hook] = $callback;
            return true;
        }
        require dirname(__DIR__, 7) . self::PLUGIN;
    }

    protected function setUp(): void
    {
        $this->silentServer = stream_socket_server('tcp://127.0.0.1:0');
        $this->proxy = 'socks5h://' . stream_socket_get_name($this->silentServer, false);
        putenv('WORDPRESS_OIDC_SOCKS_PROXY=' . $this->proxy);
        putenv('WORDPRESS_OIDC_SOCKS_SUFFIX=.onion');
    }

    protected function tearDown(): void
    {
        putenv('WORDPRESS_OIDC_SOCKS_PROXY');
        putenv('WORDPRESS_OIDC_SOCKS_SUFFIX');
        fclose($this->silentServer);
    }

    /**
     * Send one request through a SOCKS proxy that accepts the connection and never answers.
     *
     * @param string $url         the address WordPress asks for
     * @param int $timeout        the total limit of the request, in seconds
     * @param string $callerProxy the proxy of the handle before the plugin runs, empty for none
     * @return float the seconds cURL waited until it gave up
     */
    private function secondsUntilTimeout(string $url, int $timeout, string $callerProxy): float
    {
        $handle = curl_init($url);
        curl_setopt_array($handle, [
            CURLOPT_PROXY => $callerProxy,
            CURLOPT_NOPROXY => '',
            CURLOPT_CONNECTTIMEOUT => self::CORE_CONNECT_LIMIT,
            CURLOPT_TIMEOUT => $timeout,
            CURLOPT_RETURNTRANSFER => true,
        ]);
        self::$hooks['http_api_curl']($handle, ['timeout' => $timeout], $url);
        curl_exec($handle);
        self::assertSame(CURLE_OPERATION_TIMEDOUT, curl_errno($handle), curl_error($handle));

        return curl_getinfo($handle, CURLINFO_TOTAL_TIME);
    }

    public function testAnOnionRequestMaySpendItsWholeLimitOnConnecting(): void
    {
        $timeout = self::CORE_CONNECT_LIMIT + 1;

        self::assertGreaterThanOrEqual(
            $timeout,
            $this->secondsUntilTimeout('http://auth.' . self::ONION . '/', $timeout, '')
        );
    }

    public function testAClearnetRequestKeepsTheConnectLimitOfWordPress(): void
    {
        $timeout = self::CORE_CONNECT_LIMIT + 5;

        self::assertLessThan(
            $timeout,
            $this->secondsUntilTimeout('http://auth.main.test/', $timeout, $this->proxy)
        );
    }
}
