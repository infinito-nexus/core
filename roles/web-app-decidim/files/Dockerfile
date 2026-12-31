ARG DECIDIM_IMAGE
ARG DECIDIM_VERSION
FROM ${DECIDIM_IMAGE}:${DECIDIM_VERSION}

ARG DECIDIM_PATCH_SCRIPT_HOST_REL
ARG DECIDIM_PATCH_SCRIPT_DOCKER
ARG DECIDIM_PATCH_RUBY_HOST_REL
ARG DECIDIM_PATCH_RUBY_DOCKER

RUN echo "gem 'omniauth_openid_connect'" >> /code/Gemfile && \
    echo "gem 'aws-sdk-s3', require: false" >> /code/Gemfile && \
    cd /code && bundle install --quiet
RUN chmod a+r /code/config/master.key

COPY ${DECIDIM_PATCH_SCRIPT_HOST_REL} ${DECIDIM_PATCH_SCRIPT_DOCKER}
COPY ${DECIDIM_PATCH_RUBY_HOST_REL}/ ${DECIDIM_PATCH_RUBY_DOCKER}/
COPY ${DECIDIM_PATCH_RUBY_HOST_REL}/initializers/ /code/config/initializers/
RUN DECIDIM_PATCH_RUBY_DOCKER=${DECIDIM_PATCH_RUBY_DOCKER} python3 ${DECIDIM_PATCH_SCRIPT_DOCKER}
RUN cp ${DECIDIM_PATCH_RUBY_DOCKER}/initializers/infinito_rbac.rb /code/config/initializers/infinito_rbac.rb
