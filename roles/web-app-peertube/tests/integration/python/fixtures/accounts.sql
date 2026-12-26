CREATE TABLE public."user" (
    id                      SERIAL PRIMARY KEY,
    username                VARCHAR(255) NOT NULL UNIQUE,
    email                   VARCHAR(400) NOT NULL UNIQUE,
    role                    INTEGER NOT NULL,
    "noWelcomeModal"        BOOLEAN NOT NULL DEFAULT false,
    "pluginAuth"            VARCHAR(255),
    "pluginAuthExternalId"  VARCHAR(255),
    "lastLoginDate"         TIMESTAMP WITH TIME ZONE
);
CREATE UNIQUE INDEX "user_plugin_auth_plugin_auth_external_id"
    ON public."user" ("pluginAuth", "pluginAuthExternalId")
    WHERE "pluginAuthExternalId" IS NOT NULL;

CREATE TABLE public."oAuthToken" (
    id          SERIAL PRIMARY KEY,
    "authName"  VARCHAR(255),
    "userId"    INTEGER NOT NULL REFERENCES public."user" (id) ON DELETE CASCADE
);
