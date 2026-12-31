ARG XWIKI_IMAGE
ARG XWIKI_VERSION
FROM ${XWIKI_IMAGE}:${XWIKI_VERSION}
COPY java-with-ca-trust.sh /usr/local/bin/java-with-ca-trust.sh
COPY xwiki-entrypoint.sh /usr/local/bin/infinito-xwiki-entrypoint.sh
RUN chmod 0755 /usr/local/bin/java-with-ca-trust.sh /usr/local/bin/infinito-xwiki-entrypoint.sh
RUN sed -i \
      -e '/<Valve className="org\.apache\.catalina\.valves\.AccessLogValve"/,/\/>/c<Valve className="org.apache.catalina.valves.AccessLogValve" directory="/dev" prefix="stdout" rotatable="false" buffered="false" pattern="%{X-Real-IP}i - %u %t &quot;%m %U %H&quot; %s %b &quot;%a&quot;" />' \
      /usr/local/tomcat/conf/server.xml && \
    grep -q 'AccessLogValve" directory="/dev" prefix="stdout"' /usr/local/tomcat/conf/server.xml
RUN sed -i 's#</session-timeout>#&<tracking-mode>COOKIE</tracking-mode>#' /usr/local/tomcat/conf/web.xml && \
    grep -q '<tracking-mode>COOKIE</tracking-mode>' /usr/local/tomcat/conf/web.xml
RUN sed -i \
      -e 's/[0-9][a-z-]*\.org\.apache\.juli\.AsyncFileHandler, //g' \
      -e '/^org\.apache\.catalina\.core\.ContainerBase\..*\.handlers = /d' \
      /usr/local/tomcat/conf/logging.properties && \
    grep -q '^handlers = java\.util\.logging\.ConsoleHandler' /usr/local/tomcat/conf/logging.properties && \
    ! grep -E '^[^#]*handlers *=.*FileHandler' /usr/local/tomcat/conf/logging.properties
RUN sed -i \
      -e '/<appender name="filelog"/,/<\/appender>/d' \
      -e '/<appender-ref ref="filelog"\/>/d' \
      -e "s/\[%t\] \(.*\) %m /[%.-500replace(%t){'(?s)[\\\\r\\\\n;?].*', ''}] \1 %.-2000replace(%m){'[\\\\r\\\\n]+', ' '} /" \
      /usr/local/tomcat/webapps/ROOT/WEB-INF/classes/logback.xml && \
    grep -q '\[%[.]-500replace(%t).*%[.]-2000replace(%m)' /usr/local/tomcat/webapps/ROOT/WEB-INF/classes/logback.xml && \
    [ "$(grep -c '<appender-ref' /usr/local/tomcat/webapps/ROOT/WEB-INF/classes/logback.xml)" = 1 ] && \
    ! grep 'FileAppender\|"filelog"' /usr/local/tomcat/webapps/ROOT/WEB-INF/classes/logback.xml
ENTRYPOINT ["/usr/local/bin/java-with-ca-trust.sh", "/usr/local/bin/infinito-xwiki-entrypoint.sh"]
CMD ["xwiki"]
