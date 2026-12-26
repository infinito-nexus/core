<?php

if (!defined('sugarEntry') || basename($_SERVER['PHP_SELF']) !== $_SERVER['PHP_SELF'] || !str_ends_with($_SERVER['PHP_SELF'], '.php')) {
    die('Bad data passed in');
}

function hook_file(string $module): string
{
    return 'custom/modules/' . ($module === '' ? '' : $module . '/') . 'logic_hooks.json';
}

final class LogicHook
{
    public function loadHooks($module): array
    {
        return is_file(hook_file($module)) ? json_decode(file_get_contents(hook_file($module)), true) : [];
    }

    public function call(string $module, string $event, object ...$bean): void
    {
        foreach ($this->loadHooks($module)[$event] ?? [] as [, , $file, $class, $method]) {
            require_once $file;
            (new $class())->$method(...$bean);
        }
    }
}

final class DBManagerFactory
{
    public static function getInstance(): self
    {
        return new self();
    }

    public function quoted(string $text): string
    {
        return "'{$text}'";
    }

    public function getOne(string $sql): string
    {
        return getenv('ACCOUNTS_WITH_THE_APP');
    }
}

function translate(string $label): string
{
    return $label;
}

function check_logic_hook_file($module, $event, $entry): void
{
    if (getenv('READ_ONLY')) {
        return;
    }
    $hooks = (new LogicHook())->loadHooks($module);
    $hooks[$event][] = $entry;
    file_put_contents(hook_file($module), json_encode($hooks));
}

(new LogicHook())->call('', 'after_entry_point');
