ARG CRYPTPAD_BASE
FROM ${CRYPTPAD_BASE}

RUN set -eu; \
    ./install-office.sh --accept-license; \
    for fonts in www/common/onlyoffice/dist/v*/fonts/fonts; do \
      for pair in \
        arial:Arimo-Regular arialbd:Arimo-Bold ariali:Arimo-Italic arialbi:Arimo-BoldItalic \
        calibri:Carlito-Regular calibrib:Carlito-Bold calibrii:Carlito-Italic calibriz:Carlito-BoldItalic; \
      do \
        cp "${fonts}/${pair#*:}.ttf" "${fonts}/${pair%:*}.ttf"; \
      done; \
    done

RUN sed -i "s/Msg\.ssoauth_form_hint_register/Msg.register_warning_note/" customize.dist/pages/ssoauth.js \
 && grep -q "Msg\.register_warning_note" customize.dist/pages/ssoauth.js

RUN chmod 1777 customize

ARG CRYPTPAD_SSO_REPO_URL
ARG CRYPTPAD_SSO_COMMIT

RUN git init -q lib/plugins/sso \
 && git -C lib/plugins/sso fetch -q --depth=1 "${CRYPTPAD_SSO_REPO_URL}" "${CRYPTPAD_SSO_COMMIT}" \
 && git -C lib/plugins/sso checkout -q --detach FETCH_HEAD \
 && rm -rf lib/plugins/sso/.git \
 && npm ci --prefix lib/plugins/sso --omit=dev --ignore-scripts --no-fund --no-audit
