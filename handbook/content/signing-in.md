---
title: Signing in
description: How to sign in to Fact Spreader, what two-factor authentication asks for, and what the sign-in overlay means.
---

Fact Spreader accounts are created by an administrator on the instance; there is no public
sign-up. Sign in with the email address and password that were set up for you. If your
account uses two-factor authentication, the form also asks for the six-digit code from your
authenticator app; a recovery code works instead of the code.

The form asks for all three at once:

![The sign-in form with email address, password and TOTP code fields and a Sign in button](assets/sign-in.png)

If signing in fails, the message names all three factors — email address, password and
TOTP code — because the sign-in does not say which one was wrong. Check the code, and that
it is the current one, as well as the email address and password.

## Sessions

A session lasts twelve hours. Closing the tab does not end it, and leaving it open does not
extend it: after twelve hours the session is gone, even in a tab that was never closed.

Most pages need a session: the editorial queue, document submission, the archive, chat, raw
retrieval, the admin pages and the settings. The check page and this handbook stay readable
without one, but starting a check asks you to sign in.

## When the session ends in an open tab

If a page needs a session and there is none, the application covers the page with a sign-in
box and greys out what is behind it. Signing in there continues on the page you were on; the
address stays the same, including a link to a specific document or report.

The box also appears when the tab or browser window becomes active again and the session
has ended while it was out of view. The application checks every such return, not only
after a long time in the background, and it checks pages that otherwise work without a
session as long as you were signed in on them. A visitor who never signed in is not asked
until an action needs a session. The box says that the session expired, so the reason is
visible instead of the page failing quietly. A request that reports an ended session opens
the same box.

Closing the box without signing in leaves a page that works without a session as it is. On a
page that needs a session, it sends you to the check page, because that page cannot show
anything useful signed out.

## Signing out

Open the account menu in the header (your name) and choose **Sign out**. Signing out ends the
session on the server, so other tabs of the same browser have to sign in again as well.
