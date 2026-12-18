ARG XWIKI_IMAGE
ARG XWIKI_VERSION
FROM ${XWIKI_IMAGE}:${XWIKI_VERSION}
ARG XWIKI_ACCESS_LOG_DAYS
COPY xwiki-entrypoint.sh /usr/local/bin/infinito-xwiki-entrypoint.sh
RUN chmod 0755 /usr/local/bin/infinito-xwiki-entrypoint.sh \
 && sed -i "s#prefix=\"localhost_access_log\" suffix=\".txt\"#prefix=\"localhost_access_log\" suffix=\".txt\" maxDays=\"${XWIKI_ACCESS_LOG_DAYS}\"#" /usr/local/tomcat/conf/server.xml \
 && grep -q "maxDays=\"${XWIKI_ACCESS_LOG_DAYS}\"" /usr/local/tomcat/conf/server.xml
ENTRYPOINT ["/usr/local/bin/infinito-xwiki-entrypoint.sh"]
CMD ["xwiki"]
