<?php // nocheck: mirrored-unit-test - the swarm drill pipes it into the wiki's own maintenance console, which creates the reader in the live database
$reader = MediaWiki\User\User::createNew("Swarm drill") ?? MediaWiki\User\User::newFromName("Swarm drill");
$prefix = $GLOBALS["wgCookiePrefix"];
echo "Server: {$GLOBALS["wgCanonicalServer"]}\nCookie: {$prefix}UserID={$reader->getId()}; {$prefix}Token={$reader->getToken()}\n";
