# NGINX Location Templates

This directory contains Jinja2 templates for different NGINX `location` blocks, each designed to proxy and optimize different types of web traffic. These templates are used by the `sys-svc-proxy` role to modularize and standardize reverse proxy configuration across a wide variety of applications.

---

## Overview of Files

### `html.conf.j2`

- **Purpose:**  
  Handles "normal" web traffic such as HTML pages, API endpoints, and general HTTP(S) requests.
- **Features:**  
  - Proxies requests to the backend service.
  - Optionally integrates with OAuth2 proxy for authentication.
  - Sets all necessary proxy headers.
  - Applies a Content Security Policy header.
  - Activates buffering for advanced features such as Lua-based string replacements.
  - Supports WebSocket upgrades for hybrid APIs.

---

### `ws.conf.j2`

- **Purpose:**  
  Handles WebSocket connections, enabling real-time features such as live updates or chats.
- **Features:**  
  - Sets all headers required for WebSocket upgrades.
  - Disables proxy buffering (required for WebSockets).
  - Uses `tcp_nodelay` for low latency.
  - Proxies traffic to the backend WebSocket server.

---

## Usage

These templates are intended for inclusion in larger NGINX configuration files via Jinja2.  
They modularize your configuration by separating HTML and WebSocket proxying, allowing for clear, reusable, and maintainable reverse proxy logic.

- Use `html.conf.j2` for standard application HTTP/S endpoints.
- Use `ws.conf.j2` for dedicated WebSocket endpoints.

---

## Best Practices

- Only enable WebSocket proxying (`ws.conf.j2`) for routes that actually require it, to avoid breaking buffering for standard HTTP.
- Keep templates modular for maintainability and scalability as your application grows.
