# NGINX Global Matomo & Theming Modifier Role

## Description

This role enhances your NGINX configuration by conditionally injecting global Matomo tracking and theming elements into your HTML responses. It uses NGINX sub-filters to seamlessly add tracking scripts and CSS links to your web pages.

---

## Overview

This role core role for Nginx HTML injection of Matomo, theming, iFrame and JS snippets based on application feature flags.

## Features

- **Global Matomo Tracking**  
  The role includes Matomo tracking configuration and injects the corresponding tracking script into your HTML.

- **Global Theming**  
  The role injects a global CSS link for consistent theming across your site.

- **Smart Injection**  
  Uses NGINX's `sub_filter` to insert the tracking and theming snippets right before the closing `</head>` tag of your HTML documents.
  A document that starts with the HTML doctype but has neither a head nor a body tag, such as a bare error page, gets a head, and a missing closing body tag is added, so the snippets reach it too.
  A document with a body tag but without a head gets the head snippets at the start of its body.
  Fragments without a doctype stay as they are.

This will automatically activate Matomo tracking and/or global theming based on your configuration.
