# shellcheck shell=sh
export CHROMIUM_FLAGS="${CHROMIUM_FLAGS} --proxy-server=127.0.0.1:9 --proxy-bypass-list=<-loopback>;127.0.0.1 --force-webrtc-ip-handling-policy=disable_non_proxied_udp"
