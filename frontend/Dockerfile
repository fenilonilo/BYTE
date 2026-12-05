# The panel as a container for the owner's PC (not the server): static files behind nginx.
# Build and start once from this folder: docker compose up -d --build
FROM nginx:1.27-alpine
COPY . /usr/share/nginx/html
# sed: a Windows checkout may turn the script's line endings into CRLF
RUN cd /usr/share/nginx/html \
 && mv docker/nginx.conf /etc/nginx/conf.d/default.conf \
 && mv docker/40-byte-server.sh /docker-entrypoint.d/40-byte-server.sh \
 && sed -i 's/\r$//' /docker-entrypoint.d/40-byte-server.sh \
 && chmod 755 /docker-entrypoint.d/40-byte-server.sh \
 && rmdir docker
