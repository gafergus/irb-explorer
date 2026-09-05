"""An OIDC provider we run in process, with a directory of its own.

Demos and local development need a login that behaves like the customer's
IdP will: a redirect, a code, a token exchange, and claims. Nothing here is
reachable unless `AuthSettings.provider == "mock"` -- `create_app` decides
whether to mount the router at all, so a customer deployment cannot mint
directory users through it.
"""
