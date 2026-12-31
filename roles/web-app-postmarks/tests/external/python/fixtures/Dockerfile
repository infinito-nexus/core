ARG NODE_BASE
FROM ${NODE_BASE}
ENV OWNER=999:999
RUN mkdir -p /app/.data && chown "${OWNER}" /app/.data
USER ${OWNER}
CMD ["sleep", "600"]
