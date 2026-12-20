ARG XWIKI_IMAGE
ARG XWIKI_VERSION
FROM ${XWIKI_IMAGE}:${XWIKI_VERSION}
ARG XWIKI_ACCESS_LOG_DAYS
COPY java-with-ca-trust.sh /usr/local/bin/java-with-ca-trust.sh
COPY xwiki-entrypoint.sh /usr/local/bin/infinito-xwiki-entrypoint.sh
RUN chmod 0755 /usr/local/bin/java-with-ca-trust.sh /usr/local/bin/infinito-xwiki-entrypoint.sh \
 && sed -i -e "s#prefix=\"localhost_access_log\" suffix=\".txt\"#prefix=\"localhost_access_log\" suffix=\".txt\" maxDays=\"${XWIKI_ACCESS_LOG_DAYS}\"#" -e 's#pattern="%h %l %u %t &quot;%r&quot; %s %b"#pattern="%h %l %u %t \&quot;%m %U %H\&quot; %s %b"#' /usr/local/tomcat/conf/server.xml \
 && grep -q "maxDays=\"${XWIKI_ACCESS_LOG_DAYS}\"" /usr/local/tomcat/conf/server.xml \
 && grep -q 'pattern="%h %l %u %t &quot;%m %U %H&quot; %s %b"' /usr/local/tomcat/conf/server.xml
ENTRYPOINT ["/usr/local/bin/java-with-ca-trust.sh", "/usr/local/bin/infinito-xwiki-entrypoint.sh"]
CMD ["xwiki"]
