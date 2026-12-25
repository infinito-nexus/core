<?php

declare(strict_types=1);

use Drupal\Core\Extension\Requirement\RequirementSeverity;
use Drupal\Core\Update\DatabaseUpdate;
use Drush\Drupal\DrupalUtil;

require_once DRUPAL_ROOT . '/core/includes/install.inc';
drupal_load_updates();

$requirements = \Drupal::service(DatabaseUpdate::class)->getRequirements();
RequirementSeverity::convertLegacyIntSeveritiesToEnums($requirements, basename(__FILE__));
foreach ($requirements as $requirement) {
    if (($requirement['severity'] ?? null) === RequirementSeverity::Error) {
        $texts = array_intersect_key($requirement, array_flip(['title', 'value', 'description']));
        echo implode(': ', array_map(trim(...), array_map(DrupalUtil::drushRender(...), $texts))), PHP_EOL;
    }
}
