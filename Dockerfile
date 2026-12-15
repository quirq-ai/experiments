# Ghod Dod Road, Surat in 3D: one static page served by nginx on port 8080, running as a non-root user.
# The source downloads (data/) and the build scripts (tools/) stay out of the image:
# the map data is already packed into index.html.
FROM nginxinc/nginx-unprivileged:1.30-alpine-slim
# Pull the latest Alpine security fixes on every build, then drop back to the image's non-root user.
USER root
RUN apk upgrade --no-cache
USER 101
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY index.html /usr/share/nginx/html/
EXPOSE 8080
