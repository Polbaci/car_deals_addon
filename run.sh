#!/usr/bin/with-contenv bashio
bashio::log.info "Pornesc Car Deals..."
cd /srv
exec python3 -u -m app.main
