# OpenLDAP group LDIFs

This folder contains files which are importet via ldapadd without any specific logic.
ldapadd leaves a group that exists as it is, so [`07_members.yml`](../../../tasks/07_members.yml) then adds the users this deploy created.
