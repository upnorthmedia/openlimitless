<!-- Written by scripts/api-reference from openapi.yaml. Change that, then run it. -->

# API reference

Wordfob server, API version 0.1.0. [How to get a token and make a first call](README.md). [openapi.yaml](openapi.yaml) is the description this is built from.

The one description of the API between the server and its apps. The server and the iPhone
app both test themselves against `openapi.yaml` and the example files beside it.

A phone signs in with its token. A browser signs in with a cookie, which works only for
requests that the server's own pages make: they carry `Sec-Fetch-Site: same-origin`, which
browsers write themselves. A cookie that another page sends is refused with `other_site`.

- Everything is JSON except the pages, their files, a recording's audio and an export.
- Every signed-in JSON answer carries `restore_id`, except those of `/mcp`, whose form the
  Model Context Protocol sets. It changes when the server's database is restored from a
  backup. A client that sees a new one checks its pages again before it calls anything
  backed up.
- Ids are strings. Clients compare them and never look inside. Pendant and storage ids
  are 64-bit numbers written in decimal, because JSON numbers lose digits that large.
- Times are UTC in whole seconds, such as `2026-12-24T15:04:05Z`. Durations and word times
  are in milliseconds.
- Hashes are SHA-256 in lowercase hex.
- Clients ignore fields they do not know, so fields can be added.
- A route that is described here may not be built yet. ROADMAP.md says what is.

Base address: `http://127.0.0.1:8080`. On the server's own computer. A phone uses the server's private HTTPS address.

A token goes in the header `Authorization: Bearer <token>`. The token a device got when it was paired. It works until the device is revoked.

A token goes in the header `Authorization: Bearer <token>`. The token `wordfob tokens create` made for a tool. It opens `/mcp` and nothing else, and
works until it is revoked.

A browser's session is in the cookie `__Host-wordfob`. Set by `POST /v1/session`, and accepted only from the server's own pages.

## Routes

| Route | What it does |
| --- | --- |
| [`GET /`](#get-) | The web app |
| [`GET /recordings/{id}`](#get-recordingsid) | The web app, opened at a recording |
| [`GET /server`](#get-server) | The web app, opened at the page about the server |
| [`GET /assets/{name}`](#get-assetsname) | A file the web app's page needs |
| [`GET /healthz`](#get-healthz) | Whether the server works, and when it was last backed up |
| [`GET /pair`](#get-pair) | The page a pairing QR code opens |
| [`POST /v1/pair`](#post-v1pair) | Trade a pairing code for a device token |
| [`POST /v1/session`](#post-v1session) | Trade a pairing code for a browser session |
| [`DELETE /v1/session`](#delete-v1session) | End the session |
| [`GET /v1/me`](#get-v1me) | The paired device, its owner, the server and who is sent the words |
| [`POST /v1/pages/check`](#post-v1pagescheck) | Ask which pages the server does not hold |
| [`POST /v1/pages`](#post-v1pages) | Store pages |
| [`GET /v1/deletions`](#get-v1deletions) | Everything that was deleted, in the order it last changed |
| [`POST /v1/deletions`](#post-v1deletions) | Delete a recording |
| [`POST /v1/deletions/{id}/undo`](#post-v1deletionsidundo) | Bring a deleted recording back |
| [`POST /v1/deletions/{id}/erase`](#post-v1deletionsiderase) | Erase a deleted recording now |
| [`GET /v1/recordings`](#get-v1recordings) | Recordings, newest first |
| [`GET /v1/recordings/{id}`](#get-v1recordingsid) | One recording |
| [`GET /v1/transcript`](#get-v1transcript) | The transcript of a recording the phone knows by its pages |
| [`GET /v1/recordings/{id}/transcript`](#get-v1recordingsidtranscript) | The transcript of a recording |
| [`POST /v1/recordings/{id}/transcript`](#post-v1recordingsidtranscript) | Transcribe a recording once more, with the engine and the vocabulary of now |
| [`PUT /v1/recordings/{id}/lines`](#put-v1recordingsidlines) | Correct what was heard |
| [`PUT /v1/recordings/{id}/lines/speaker`](#put-v1recordingsidlinesspeaker) | Say who said single lines |
| [`PUT /v1/recordings/{id}/title`](#put-v1recordingsidtitle) | Correct a recording's title |
| [`DELETE /v1/recordings/{id}/corrections/{correction_id}`](#delete-v1recordingsidcorrectionscorrection_id) | Forget a correction that no longer fits |
| [`GET /v1/vocabulary`](#get-v1vocabulary) | The words the server should know, such as names |
| [`PUT /v1/vocabulary`](#put-v1vocabulary) | Replace the list |
| [`PUT /v1/recordings/{id}/speakers/{number}`](#put-v1recordingsidspeakersnumber) | Say who a speaker is |
| [`GET /v1/people`](#get-v1people) | Everyone who has been named, by name |
| [`PUT /v1/people/self`](#put-v1peopleself) | Mark a named speaker as yourself |
| [`PATCH /v1/people/{id}`](#patch-v1peopleid) | Change someone's name in every recording |
| [`DELETE /v1/people/{id}`](#delete-v1peopleid) | Forget someone's name and voice |
| [`GET /v1/recordings/{id}/audio`](#get-v1recordingsidaudio) | A recording's audio, as Opus in an Ogg or MP4 file |
| [`GET /v1/export`](#get-v1export) | Recordings in open formats, as a zip |
| [`GET /v1/search`](#get-v1search) | Find recordings by their words and by what they mean |
| [`POST /v1/ask`](#post-v1ask) | Answer a question from what was said |
| [`GET /v1/recaps`](#get-v1recaps) | What happened on each day, newest first |
| [`POST /mcp`](#post-mcp) | How Claude and other tools search and read recordings |
| [`GET /v1/devices`](#get-v1devices) | The devices that are let in, the one used last first |
| [`DELETE /v1/devices/{id}`](#delete-v1devicesid) | Refuse a device from its next request on |
| [`GET /v1/tool-tokens`](#get-v1tool-tokens) | The tools that are let in, the one used last first |
| [`DELETE /v1/tool-tokens/{id}`](#delete-v1tool-tokensid) | Refuse a tool from its next request on |
| [`POST /v1/pairing-codes`](#post-v1pairing-codes) | Make a code that pairs one more device |
| [`GET /v1/pairing-codes/{id}`](#get-v1pairing-codesid) | Which device has used a code |
| [`GET /v1/storage`](#get-v1storage) | How much room the recordings take on the server |
| [`GET /v1/jobs`](#get-v1jobs) | The work that waits, runs or has failed |
| [`POST /v1/jobs/{id}/retry`](#post-v1jobsidretry) | Queue one failed job again |
| [`GET /v1/backups`](#get-v1backups) | How the server's backups are doing |
| [`POST /v1/backups`](#post-v1backups) | Ask for a backup now |
| [`GET /v1/changes`](#get-v1changes) | What was changed about the server, from which device and when |

### GET /

The web app.

Needs no token.

#### Answer 200

The web app's page. It is the same for everyone, and it signs in by itself.

Sent as `text/html`.

Body: string.

#### Answer 404

`not_found`. There is no such file, or the server was built without the web app.

Sent as `application/json`.

Body: [Error](#error).

### GET /recordings/{id}

The web app, opened at a recording.

Needs no token.

The page does not depend on `id`, so it does not say whether there is such a recording.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `id` | path | [Id](#id) | yes |  |

#### Answer 200

The web app's page. It is the same for everyone, and it signs in by itself.

Sent as `text/html`.

Body: string.

#### Answer 404

`not_found`. There is no such file, or the server was built without the web app.

Sent as `application/json`.

Body: [Error](#error).

### GET /server

The web app, opened at the page about the server.

Needs no token.

#### Answer 200

The web app's page. It is the same for everyone, and it signs in by itself.

Sent as `text/html`.

Body: string.

#### Answer 404

`not_found`. There is no such file, or the server was built without the web app.

Sent as `application/json`.

Body: [Error](#error).

### GET /assets/{name}

A file the web app's page needs.

Needs no token.

A name stands for one content for good, so browsers keep these files.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `name` | path | string | yes |  |

#### Answer 200

The script, style, font or picture.

Sent as `*/*`.

#### Answer 404

`not_found`. There is no such file, or the server was built without the web app.

Sent as `application/json`.

Body: [Error](#error).

### GET /healthz

Whether the server works, and when it was last backed up.

Needs no token.

#### Answer 200

The server works, or it is upgrading its database. An upgrade can take long and is no
fault, so it is not answered with 503. Until it is done, every other route answers 503.

Sent as `application/json`.

Body: [Health](#health).

<details>
<summary>Example: healthy</summary>

```json
{
  "status": "ok",
  "version": "0.1.0",
  "server_id": "c2a8f6f0-9d1e-4f3c-b0a7-5be1f8f7d3e2",
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "database": "ok",
  "backups": "ok",
  "last_backup_at": "2026-12-24T09:00:12Z",
  "last_restore_check_at": "2026-12-24T09:01:40Z"
}
```

</details>

<details>
<summary>Example: upgrading</summary>

```json
{
  "status": "upgrading",
  "version": "0.1.0",
  "server_id": null,
  "restore_id": null,
  "database": "upgrading",
  "backups": null,
  "last_backup_at": null,
  "last_restore_check_at": null
}
```

</details>

#### Answer 503

The server cannot reach its database, or has not upgraded it.

Sent as `application/json`.

Body: [Health](#health).

<details>
<summary>Example: unavailable</summary>

```json
{
  "status": "unavailable",
  "version": "0.1.0",
  "server_id": null,
  "restore_id": null,
  "database": "unreachable",
  "backups": null,
  "last_backup_at": null,
  "last_restore_check_at": null
}
```

</details>

<details>
<summary>Example: not upgraded</summary>

```json
{
  "status": "unavailable",
  "version": "0.1.0",
  "server_id": null,
  "restore_id": null,
  "database": "not_upgraded",
  "backups": null,
  "last_backup_at": null,
  "last_restore_check_at": null
}
```

</details>

### GET /pair

The page a pairing QR code opens.

Needs no token.

The QR code holds `https://<public address>/pair?code=<code>`. The iPhone app's own
scanner reads the address and code from it. Any other camera opens this page, whose
button opens the app at
`wordfob://pair?server=<https address, percent-encoded>&code=<code>`.
Opening the page never uses up the code.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `code` | query | string | yes |  |

#### Answer 200

The page. It looks the same whether or not the code is valid.

Sent as `text/html`.

Body: string.

#### Answer 422

`invalid_request`. The request does not have the described shape.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: invalid request</summary>

```json
{
  "error": {
    "code": "invalid_request",
    "message": "body.pages: Field required"
  }
}
```

</details>

### POST /v1/pair

Trade a pairing code for a device token.

Needs no token.

The code works once, within 10 minutes of being made. The token is shown only in this
answer.

#### Request

Sent as `application/json`.

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `code` | string | yes |  |
| `device_name` | string | yes | Without control characters. At least 1 character, at most 200 characters, matches `^[^\x00-\x1f\x7f-\x9f]*$`. |
| `platform` | string | yes | Such as `ios`. At least 1 character, at most 50 characters, matches `^[^\x00-\x1f\x7f-\x9f]*$`. |
| `app_version` | string | yes | At most 50 characters. |

<details>
<summary>Example: iphone</summary>

```json
{
  "code": "Zk3vQ0d7mXr1sT9uYwB2cA",
  "device_name": "iPhone",
  "platform": "ios",
  "app_version": "1.0"
}
```

</details>

#### Answer 201

The device is paired.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `token` | string | yes | Sent as `Authorization: Bearer <token>`. |
| `device` | [Device](#device) | yes |  |
| `owner` | [Owner](#owner) | yes |  |
| `server` | [Server](#server) | yes |  |
| `language_model` | [LanguageModel](#languagemodel) | yes |  |
| `tools` | [Tools](#tools) | yes |  |

<details>
<summary>Example: paired</summary>

```json
{
  "token": "p3Vt0b9hQk2nYw7sJxE5dLr8uZc1mAf4gTi6oNqXvBk",
  "device": {
    "id": "019b56a1-3c40-7e0b-9a55-0c8f3a0f7c11",
    "name": "iPhone"
  },
  "owner": {
    "id": "019b569f-81d2-7c8f-8a3b-62d1f5f0c9aa",
    "name": "Owner"
  },
  "server": {
    "id": "c2a8f6f0-9d1e-4f3c-b0a7-5be1f8f7d3e2",
    "name": "Wordfob",
    "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
    "version": "0.1.0"
  },
  "language_model": {
    "provider": "none"
  },
  "tools": []
}
```

</details>

#### Answer 401

`code_invalid`. The code is unknown, used or expired; the answer does not say which.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: code invalid</summary>

```json
{
  "error": {
    "code": "code_invalid",
    "message": "This pairing code does not work. Make a new one on the server."
  }
}
```

</details>

#### Answer 413

`too_large`. A pairing request is at most 16 KiB.

Sent as `application/json`.

Body: [Error](#error).

#### Answer 422

`invalid_request`. The request does not have the described shape.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: invalid request</summary>

```json
{
  "error": {
    "code": "invalid_request",
    "message": "body.pages: Field required"
  }
}
```

</details>

#### Answer 429

`too_many_attempts`. After 10 wrong tries the code on the server stops working, even
for whoever has it. Make a new one there.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: too many attempts</summary>

```json
{
  "error": {
    "code": "too_many_attempts",
    "message": "Too many wrong codes. Make a new one on the server."
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### POST /v1/session

Trade a pairing code for a browser session.

Needs no token.

For the server's own page only. The code is the one that pairs a phone, with the same
limits. The browser becomes a device, and its token is in the cookie alone, where no
script can read it. The session ends when somebody signs out or revokes the device, and
when the browser has not been used for 90 days.

#### Request

Sent as `application/json`.

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `code` | string | yes |  |
| `device_name` | string | yes | At least 1 character, at most 200 characters, matches `^[^\x00-\x1f\x7f-\x9f]*$`. |

<details>
<summary>Example: browser</summary>

```json
{
  "code": "Zk3vQ0d7mXr1sT9uYwB2cA",
  "device_name": "Safari on Mac"
}
```

</details>

#### Answer 201

The browser is signed in.

Header `Set-Cookie`: `__Host-wordfob`, with HttpOnly, Secure, SameSite=Strict and Path=/.

Sent as `application/json`.

Body: [Me](#me).

<details>
<summary>Example: signed in</summary>

```json
{
  "device": {
    "id": "019b56c4-77b0-7d21-8e6f-2f9b1c5a4d38",
    "name": "Safari on Mac"
  },
  "owner": {
    "id": "019b569f-81d2-7c8f-8a3b-62d1f5f0c9aa",
    "name": "Owner"
  },
  "server": {
    "id": "c2a8f6f0-9d1e-4f3c-b0a7-5be1f8f7d3e2",
    "name": "Wordfob",
    "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
    "version": "0.1.0"
  },
  "language_model": {
    "provider": "local"
  },
  "tools": []
}
```

</details>

#### Answer 401

`code_invalid`. The code is unknown, used or expired; the answer does not say which.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: code invalid</summary>

```json
{
  "error": {
    "code": "code_invalid",
    "message": "This pairing code does not work. Make a new one on the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 413

`too_large`. A sign-in request is at most 16 KiB.

Sent as `application/json`.

Body: [Error](#error).

#### Answer 422

`invalid_request`. The request does not have the described shape.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: invalid request</summary>

```json
{
  "error": {
    "code": "invalid_request",
    "message": "body.pages: Field required"
  }
}
```

</details>

#### Answer 429

`too_many_attempts`. As for pairing a phone, after 10 wrong tries.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: too many attempts</summary>

```json
{
  "error": {
    "code": "too_many_attempts",
    "message": "Too many wrong codes. Make a new one on the server."
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### DELETE /v1/session

End the session.

Needs a device token or a browser's session.

Revokes the device that asks, so its cookie or token is refused from now on. A pairing code
that it made and nobody has used ends too.

#### Answer 204

Signed out. The cookie is removed as well.

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### GET /v1/me

The paired device, its owner, the server and who is sent the words.

Needs a device token or a browser's session.

#### Answer 200

The token is valid. `restore_id` is inside `server`.

Sent as `application/json`.

Body: [Me](#me).

<details>
<summary>Example: me</summary>

```json
{
  "device": {
    "id": "019b56a1-3c40-7e0b-9a55-0c8f3a0f7c11",
    "name": "iPhone"
  },
  "owner": {
    "id": "019b569f-81d2-7c8f-8a3b-62d1f5f0c9aa",
    "name": "Owner"
  },
  "server": {
    "id": "c2a8f6f0-9d1e-4f3c-b0a7-5be1f8f7d3e2",
    "name": "Wordfob",
    "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
    "version": "0.1.0"
  },
  "language_model": {
    "provider": "hosted",
    "host": "api.openai.com"
  },
  "tools": [
    {
      "name": "Claude on my laptop"
    }
  ]
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### POST /v1/pages/check

Ask which pages the server does not hold.

Needs a device token or a browser's session.

At most 5,000 pages, in a request of at most 4 MiB.

#### Request

Sent as `application/json`.

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `pages` | array of [PageKey](#pagekey) | yes | At most 5000 items. |

<details>
<summary>Example: two pages</summary>

```json
{
  "pages": [
    {
      "pendant_id": "17293822569102707538",
      "storage_instance": "1733774400123",
      "page_index": 109,
      "sha256": "41bc438c3d26946d991bb9fbf0709b0173eee12d42a491846d1fe77413cfa432"
    },
    {
      "pendant_id": "17293822569102707538",
      "storage_instance": "1733774400123",
      "page_index": 110,
      "sha256": "e61c48fb167d194358e03480e41f9bc5e14c1758637e0a92c85e3128fe04e933"
    }
  ]
}
```

</details>

#### Answer 200

Positions, counted from 0 in the request. A page in neither list is held.

A page in `deleted` belongs to a recording that was deleted. Do not send it, and do not
call it backed up: it is gone from the server, or will be. Ask about it again now and
then, because that can be undone.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `missing` | array of integer | yes | The pages the server does not hold and wants. At least 0. |
| `deleted` | array of integer | yes | The pages that are on the list of deletions. At least 0. |

<details>
<summary>Example: second missing</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "missing": [
    1
  ],
  "deleted": []
}
```

</details>

<details>
<summary>Example: first deleted</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "missing": [],
  "deleted": [
    0
  ]
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 413

`too_large`. Send fewer pages at a time.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: too large</summary>

```json
{
  "error": {
    "code": "too_large",
    "message": "Send at most 256 pages and 4 MiB at a time."
  }
}
```

</details>

#### Answer 422

`invalid_request`. The request does not have the described shape.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: invalid request</summary>

```json
{
  "error": {
    "code": "invalid_request",
    "message": "body.pages: Field required"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### POST /v1/pages

Store pages.

Needs a device token or a browser's session.

Safe to send again: the same request gets the same answer. At most 256 pages, in a
request of at most 4 MiB (4,194,304 bytes of JSON).

#### Request

Sent as `application/json`.

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `pages` | array of [PageUpload](#pageupload) | yes | At most 256 items. |

<details>
<summary>Example: two pages</summary>

```json
{
  "pages": [
    {
      "pendant_id": "17293822569102707538",
      "storage_instance": "1733774400123",
      "page_index": 109,
      "sha256": "41bc438c3d26946d991bb9fbf0709b0173eee12d42a491846d1fe77413cfa432",
      "body": "CMiN1cSqNBABGgQyAihS",
      "session": 1,
      "run": 1
    },
    {
      "pendant_id": "17293822569102707538",
      "storage_instance": "1733774400123",
      "page_index": 110,
      "sha256": "e61c48fb167d194358e03480e41f9bc5e14c1758637e0a92c85e3128fe04e933",
      "body": "CKji2MSqNBABGgQyAihS",
      "session": 1,
      "run": 1
    }
  ]
}
```

</details>

#### Answer 200

One result per page, in the request's order.

- `stored`: these exact bytes are committed under this key, just now or earlier.
- `hash_mismatch`: the bytes do not match `sha256`. Nothing was kept.
- `invalid`: the page cannot be read, for instance because `body` is not base64.
  Nothing was kept.
- `deleted`: the page belongs to a recording that was deleted, and nothing was kept. It
  is not backed up. Do not send it again unless the deletion is undone.

One refused page does not hold back the others. What is inside a page is not judged:
one that cannot be decoded is stored like any other.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `results` | array of object | yes |  |
| `results[].status` | one of `stored`, `hash_mismatch`, `invalid`, `deleted` | yes |  |

<details>
<summary>Example: stored</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "results": [
    {
      "status": "stored"
    },
    {
      "status": "stored"
    }
  ]
}
```

</details>

<details>
<summary>Example: one of each</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "results": [
    {
      "status": "stored"
    },
    {
      "status": "hash_mismatch"
    },
    {
      "status": "invalid"
    },
    {
      "status": "deleted"
    }
  ]
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 413

`too_large`. Send fewer pages at a time.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: too large</summary>

```json
{
  "error": {
    "code": "too_large",
    "message": "Send at most 256 pages and 4 MiB at a time."
  }
}
```

</details>

#### Answer 422

`invalid_request`. The request does not have the described shape.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: invalid request</summary>

```json
{
  "error": {
    "code": "invalid_request",
    "message": "body.pages: Field required"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### GET /v1/deletions

Everything that was deleted, in the order it last changed.

Needs a device token or a browser's session.

For a device to catch up with what others deleted, undid and erased. A deletion comes again
whenever its status changes. Start without `after`, keep `next_after`, and pass it next time.
When `restore_id` has changed, start from the beginning.

Deletions stay in the list after they are erased, so that a device that was away for months
still learns of them. They hold page numbers and times, and no words.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `after` | query | string | no | `next_after` from the answer before this one. Leave it out for all of them. Matches `^[0-9]{1,18}$`. |
| `limit` | query | integer | no | At least 1, at most 200, `200` unless given. |

#### Answer 200

The deletions that changed.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `backups` | one of `none`, `ok`, `failed`, `late` | yes | How the server's backups are doing, as in Health. Unless it is `ok`, erased recordings can stay in older backups longer than `in_backups_until` says. |
| `deletions` | array of [Deletion](#deletion) | yes |  |
| `next_after` | string | yes | Pass it as `after` for what changes later. |
| `more` | boolean | yes | Whether there are more to ask for right away. |

<details>
<summary>Example: deletions</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "backups": "ok",
  "deletions": [
    {
      "id": "7d1f2c36-90a1-4f0b-8c1d-5f6f3a2b9e44",
      "pendant_id": "17293822569102707538",
      "storage_instance": "1733774400123",
      "first_page": 3,
      "last_page": 3,
      "scope": "all",
      "reason": "person",
      "status": "erased",
      "asked_at": "2026-12-20T07:31:00Z",
      "asked_by": "019b56a1-3c40-7e0b-9a55-0c8f3a0f7c11",
      "erase_after": "2026-12-20T07:31:45Z",
      "seconds_to_undo": null,
      "erased_at": "2026-12-20T07:31:47Z",
      "undone_at": null,
      "in_backups_until": "2026-12-27T09:00:00Z"
    },
    {
      "id": "0f7c9a52-6f0e-4c53-9b8e-2f5f3f1f7a10",
      "pendant_id": "17293822569102707538",
      "storage_instance": "1733774400123",
      "first_page": 100,
      "last_page": 108,
      "scope": "all",
      "reason": "person",
      "status": "waiting",
      "asked_at": "2026-12-25T18:00:00Z",
      "asked_by": "019b56a1-3c40-7e0b-9a55-0c8f3a0f7c11",
      "erase_after": "2027-01-24T18:00:00Z",
      "seconds_to_undo": 2505600,
      "erased_at": null,
      "undone_at": null,
      "in_backups_until": "2027-01-31T18:00:00Z"
    }
  ],
  "next_after": "4",
  "more": false
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 422

`invalid_request`. The request does not have the described shape.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: invalid request</summary>

```json
{
  "error": {
    "code": "invalid_request",
    "message": "body.pages: Field required"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### POST /v1/deletions

Delete a recording.

Needs a device token or a browser's session.

Deletes these pages, in every stored copy, and everything made from them. From this answer
on their recording is gone from lists, search, transcripts, audio and recaps, and its pages
are neither asked for nor taken. It can be undone for 30 days, and then it is erased. A device
that could not reach the server for a while says how much of that time is left.

Safe to send again: the client makes the id, and the same id with the same pages gets the
same deletion.

#### Request

Sent as `application/json`.

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `id` | string (uuid) | yes | Made by the client. |
| `pendant_id` | [UInt64](#uint64) | yes |  |
| `storage_instance` | [UInt64](#uint64) | yes |  |
| `first_page` | integer (int64) | yes | At least 0. |
| `last_page` | integer (int64) | yes | Not before `first_page`. At least 0. |
| `seconds_to_undo` | integer | no | How much is left of the 30 days, by the clock of the device it was deleted on. 0 when they are over, or somebody there chose to erase it at once. The server counts from this request, and from the first one with this id when it is sent again. At least 0, at most 2592000, `2592000` unless given. |

<details>
<summary>Example: nine pages</summary>

```json
{
  "id": "0f7c9a52-6f0e-4c53-9b8e-2f5f3f1f7a10",
  "pendant_id": "17293822569102707538",
  "storage_instance": "1733774400123",
  "first_page": 100,
  "last_page": 108
}
```

</details>

<details>
<summary>Example: deleted a day ago</summary>

```json
{
  "id": "0f7c9a52-6f0e-4c53-9b8e-2f5f3f1f7a10",
  "pendant_id": "17293822569102707538",
  "storage_instance": "1733774400123",
  "first_page": 100,
  "last_page": 108,
  "seconds_to_undo": 2505600
}
```

</details>

#### Answer 200

The deletion. When all these pages had been erased before, for other devices, it is
`erased` already. While they are being erased it is `erasing`, and cannot be undone.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `deletion` | [Deletion](#deletion) | yes |  |

<details>
<summary>Example: waiting</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "deletion": {
    "id": "0f7c9a52-6f0e-4c53-9b8e-2f5f3f1f7a10",
    "pendant_id": "17293822569102707538",
    "storage_instance": "1733774400123",
    "first_page": 100,
    "last_page": 108,
    "scope": "all",
    "reason": "person",
    "status": "waiting",
    "asked_at": "2026-12-25T18:00:00Z",
    "asked_by": "019b56a1-3c40-7e0b-9a55-0c8f3a0f7c11",
    "erase_after": "2027-01-24T18:00:00Z",
    "seconds_to_undo": 2505600,
    "erased_at": null,
    "undone_at": null,
    "in_backups_until": "2027-01-31T18:00:00Z"
  }
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 409

`id_taken`. This id belongs to a deletion of other pages.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: id taken</summary>

```json
{
  "error": {
    "code": "id_taken",
    "message": "This id belongs to a deletion of other pages. Make a new one."
  }
}
```

</details>

#### Answer 413

`too_large`. Send fewer pages at a time.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: too large</summary>

```json
{
  "error": {
    "code": "too_large",
    "message": "Send at most 256 pages and 4 MiB at a time."
  }
}
```

</details>

#### Answer 422

`invalid_request`. The request does not have the described shape.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: invalid request</summary>

```json
{
  "error": {
    "code": "invalid_request",
    "message": "body.pages: Field required"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### POST /v1/deletions/{id}/undo

Bring a deleted recording back.

Needs a device token or a browser's session.

Everything is as it was, with the same pages and audio. When other devices had deleted the
same recording, theirs is undone too. A part of it that another deletion has erased, or is
erasing, stays deleted. Safe to send again.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `id` | path | [Id](#id) | yes |  |

#### Answer 200

The deletion, now `undone`.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `deletion` | [Deletion](#deletion) | yes |  |

<details>
<summary>Example: undone</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "deletion": {
    "id": "0f7c9a52-6f0e-4c53-9b8e-2f5f3f1f7a10",
    "pendant_id": "17293822569102707538",
    "storage_instance": "1733774400123",
    "first_page": 100,
    "last_page": 108,
    "scope": "all",
    "reason": "person",
    "status": "undone",
    "asked_at": "2026-12-25T18:00:00Z",
    "asked_by": "019b56a1-3c40-7e0b-9a55-0c8f3a0f7c11",
    "erase_after": "2027-01-24T18:00:00Z",
    "seconds_to_undo": null,
    "erased_at": null,
    "undone_at": "2026-12-26T08:12:30Z",
    "in_backups_until": null
  }
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 404

`not_found`. The server knows no such deletion.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: not found</summary>

```json
{
  "error": {
    "code": "not_found",
    "message": "Not Found"
  }
}
```

</details>

#### Answer 409

`too_late`. The recording is erased, or is being erased now.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: too late</summary>

```json
{
  "error": {
    "code": "too_late",
    "message": "The time to undo this is over."
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### POST /v1/deletions/{id}/erase

Erase a deleted recording now.

Needs a device token or a browser's session.

Ends the time to undo it. Erasing starts at once and usually takes a few seconds. While the
storage for audio cannot be reached it goes on trying. Safe to send again.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `id` | path | [Id](#id) | yes |  |

#### Answer 200

The deletion. It is `erased` once the server has looked and nothing is left.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `deletion` | [Deletion](#deletion) | yes |  |

<details>
<summary>Example: erasing</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "deletion": {
    "id": "0f7c9a52-6f0e-4c53-9b8e-2f5f3f1f7a10",
    "pendant_id": "17293822569102707538",
    "storage_instance": "1733774400123",
    "first_page": 100,
    "last_page": 108,
    "scope": "all",
    "reason": "person",
    "status": "erasing",
    "asked_at": "2026-12-25T18:00:00Z",
    "asked_by": "019b56a1-3c40-7e0b-9a55-0c8f3a0f7c11",
    "erase_after": "2026-12-26T08:12:30Z",
    "seconds_to_undo": null,
    "erased_at": null,
    "undone_at": null,
    "in_backups_until": "2027-01-02T08:12:30Z"
  }
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 404

`not_found`. The server knows no such deletion.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: not found</summary>

```json
{
  "error": {
    "code": "not_found",
    "message": "Not Found"
  }
}
```

</details>

#### Answer 409

`undone`. This deletion was undone. Delete the recording again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: undone</summary>

```json
{
  "error": {
    "code": "undone",
    "message": "This deletion was undone."
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### GET /v1/recordings

Recordings, newest first.

Needs a device token or a browser's session.

Recordings without a time come last.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `before` | query | string | no | `next_before` from the page before this one. Leave it out for the newest. |
| `limit` | query | integer | no | At least 1, at most 100, `50` unless given. |

#### Answer 200

One page of recordings.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `recordings` | array of [ListedRecording](#listedrecording) | yes |  |
| `next_before` | string or null | yes | Pass it as `before` for older recordings. Null at the end. |

<details>
<summary>Example: recordings</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "recordings": [
    {
      "id": "019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4",
      "pendant_id": "17293822569102707538",
      "storage_instance": "1733774400123",
      "first_page": 100,
      "last_page": 108,
      "started_at": "2026-12-24T15:04:05Z",
      "duration_ms": 11740,
      "has_encrypted_audio": false,
      "transcript_status": "ready",
      "has_words": true,
      "title": "Test recording and three reminders",
      "people": ["Ben", "Priya"]
    },
    {
      "id": "019b56b2-10e1-7d3e-9d3e-0f7c2c1b9a77",
      "pendant_id": "17293822569102707538",
      "storage_instance": "1733774400123",
      "first_page": 3,
      "last_page": 3,
      "started_at": null,
      "duration_ms": 840,
      "has_encrypted_audio": true,
      "transcript_status": "queued",
      "has_words": null,
      "title": null,
      "people": []
    }
  ],
  "next_before": null
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 422

`invalid_request`. The request does not have the described shape.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: invalid request</summary>

```json
{
  "error": {
    "code": "invalid_request",
    "message": "body.pages: Field required"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### GET /v1/recordings/{id}

One recording.

Needs a device token or a browser's session.

Also answers for one without audio, which has no transcript to ask for.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `id` | path | [Id](#id) | yes |  |

#### Answer 200

The recording.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `recording` | [Recording](#recording) | yes |  |

<details>
<summary>Example: recording</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "recording": {
    "id": "019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4",
    "pendant_id": "17293822569102707538",
    "storage_instance": "1733774400123",
    "first_page": 100,
    "last_page": 108,
    "started_at": "2026-12-24T15:04:05Z",
    "duration_ms": 11740,
    "has_encrypted_audio": false,
    "transcript_status": "ready",
    "has_words": true,
    "title": "Test recording and three reminders"
  }
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 404

`not_found`. The server has no such thing, or nothing for it yet.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: not found</summary>

```json
{
  "error": {
    "code": "not_found",
    "message": "Not Found"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### GET /v1/transcript

The transcript of a recording the phone knows by its pages.

Needs a device token or a browser's session.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `pendant_id` | query | [UInt64](#uint64) | yes |  |
| `storage_instance` | query | [UInt64](#uint64) | yes |  |
| `first_page` | query | integer | yes | At least 0. |

#### Answer 200

The recording and its transcript. While `status` is `queued`, `running` or `failed`,
`text` is empty and there are no segments. `failed` comes with the reason in `error`.
Once it is `ready` it stays so while the recording grows, and `again` says how far the
words of the rest are. Only when earlier pages arrive or change, so that the words would
be at wrong times, does it start over.
`summary` is null until the transcript is ready, and for as long as nobody has chosen
a model to write it.

Who speaks is worked out after the words. While `speakers_status` is `queued`, ask
again: labels appear, and segments are cut where the speaker changes. When a recording has
grown, its earlier words keep the speakers they had until then.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `recording` | [Recording](#recording) | yes |  |
| `transcript` | [Transcript](#transcript) | yes |  |
| `summary` | [Summary](#summary) or null | yes |  |
| `corrections` | [Corrections](#corrections) | yes |  |

<details>
<summary>Example: ready</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "recording": {
    "id": "019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4",
    "pendant_id": "17293822569102707538",
    "storage_instance": "1733774400123",
    "first_page": 100,
    "last_page": 108,
    "started_at": "2026-12-24T15:04:05Z",
    "duration_ms": 11740,
    "has_encrypted_audio": false,
    "transcript_status": "ready",
    "has_words": true,
    "title": "Test recording and three reminders"
  },
  "transcript": {
    "status": "ready",
    "language": "en",
    "engine": "faster-whisper",
    "model": "small.en",
    "text": "Hello from the simulated pendant, this is a made up recording, used to test the app when no real device is connected, remember to buy coffee, call the dentist, and send the project notes on Friday.",
    "error": null,
    "again": null,
    "segments": [
      {
        "start_ms": 0,
        "end_ms": 4680,
        "said_at": "2026-12-24T15:04:05Z",
        "said_until": "2026-12-24T15:04:09Z",
        "speaker": 1,
        "text": "Hello from the simulated pendant, this is a made up recording, used to test the app",
        "words": [
          {
            "w": "Hello",
            "s": 0,
            "e": 260,
            "p": 0.88
          },
          {
            "w": "from",
            "s": 260,
            "e": 520,
            "p": 0.96
          },
          {
            "w": "the",
            "s": 520,
            "e": 660,
            "p": 0.91
          },
          {
            "w": "simulated",
            "s": 660,
            "e": 1140,
            "p": 0.94
          },
          {
            "w": "pendant,",
            "s": 1140,
            "e": 1620,
            "p": 0.9
          },
          {
            "w": "this",
            "s": 2000,
            "e": 2140,
            "p": 0.79
          },
          {
            "w": "is",
            "s": 2140,
            "e": 2320,
            "p": 1.0
          },
          {
            "w": "a",
            "s": 2320,
            "e": 2440,
            "p": 0.99
          },
          {
            "w": "made",
            "s": 2440,
            "e": 2600,
            "p": 0.95
          },
          {
            "w": "up",
            "s": 2600,
            "e": 2760,
            "p": 0.57
          },
          {
            "w": "recording,",
            "s": 2760,
            "e": 3300,
            "p": 1.0
          },
          {
            "w": "used",
            "s": 3660,
            "e": 3820,
            "p": 0.99
          },
          {
            "w": "to",
            "s": 3820,
            "e": 4060,
            "p": 1.0
          },
          {
            "w": "test",
            "s": 4060,
            "e": 4300,
            "p": 1.0
          },
          {
            "w": "the",
            "s": 4300,
            "e": 4480,
            "p": 1.0
          },
          {
            "w": "app",
            "s": 4480,
            "e": 4680,
            "p": 0.95
          }
        ],
        "heard": null
      },
      {
        "start_ms": 4680,
        "end_ms": 9800,
        "said_at": "2026-12-24T15:04:09Z",
        "said_until": "2026-12-24T15:04:14Z",
        "speaker": 1,
        "text": "when no real device is connected, remember to buy coffee, call the dentist, and send",
        "words": [
          {
            "w": "when",
            "s": 4680,
            "e": 4880,
            "p": 0.99
          },
          {
            "w": "no",
            "s": 4880,
            "e": 5020,
            "p": 0.98
          },
          {
            "w": "real",
            "s": 5020,
            "e": 5240,
            "p": 0.99
          },
          {
            "w": "device",
            "s": 5240,
            "e": 5620,
            "p": 0.98
          },
          {
            "w": "is",
            "s": 5620,
            "e": 5860,
            "p": 1.0
          },
          {
            "w": "connected,",
            "s": 5860,
            "e": 6340,
            "p": 1.0
          },
          {
            "w": "remember",
            "s": 6700,
            "e": 7020,
            "p": 0.87
          },
          {
            "w": "to",
            "s": 7020,
            "e": 7320,
            "p": 1.0
          },
          {
            "w": "buy",
            "s": 7320,
            "e": 7520,
            "p": 0.97
          },
          {
            "w": "coffee,",
            "s": 7520,
            "e": 7960,
            "p": 0.98
          },
          {
            "w": "call",
            "s": 8280,
            "e": 8480,
            "p": 0.99
          },
          {
            "w": "the",
            "s": 8480,
            "e": 8680,
            "p": 0.99
          },
          {
            "w": "dentist,",
            "s": 8680,
            "e": 8980,
            "p": 1.0
          },
          {
            "w": "and",
            "s": 9460,
            "e": 9600,
            "p": 0.99
          },
          {
            "w": "send",
            "s": 9600,
            "e": 9800,
            "p": 1.0
          }
        ],
        "heard": null
      },
      {
        "start_ms": 9800,
        "end_ms": 11240,
        "said_at": "2026-12-24T15:04:14Z",
        "said_until": "2026-12-24T15:04:16Z",
        "speaker": 1,
        "text": "the project notes on Friday.",
        "words": [
          {
            "w": "the",
            "s": 9800,
            "e": 10000,
            "p": 0.98
          },
          {
            "w": "project",
            "s": 10000,
            "e": 10360,
            "p": 0.95
          },
          {
            "w": "notes",
            "s": 10360,
            "e": 10700,
            "p": 1.0
          },
          {
            "w": "on",
            "s": 10700,
            "e": 10960,
            "p": 1.0
          },
          {
            "w": "Friday.",
            "s": 10960,
            "e": 11240,
            "p": 0.89
          }
        ],
        "heard": null
      }
    ],
    "speakers_status": "ready",
    "speakers": [
      {
        "number": 1,
        "person": null
      }
    ],
    "lines_named": false
  },
  "summary": {
    "status": "ready",
    "title": "Test recording and three reminders",
    "summary": "A made-up recording used to test the app without a real device. It ends with three reminders: buy coffee, call the dentist and send the project notes on Friday.",
    "action_items": [
      {
        "text": "Buy coffee",
        "start_ms": 7320,
        "end_ms": 7960,
        "said_at": "2026-12-24T15:04:12Z",
        "said_until": "2026-12-24T15:04:12Z"
      },
      {
        "text": "Call the dentist",
        "start_ms": 8280,
        "end_ms": 8980,
        "said_at": "2026-12-24T15:04:13Z",
        "said_until": "2026-12-24T15:04:13Z"
      },
      {
        "text": "Send the project notes on Friday",
        "start_ms": 9600,
        "end_ms": 11240,
        "said_at": "2026-12-24T15:04:14Z",
        "said_until": "2026-12-24T15:04:16Z"
      }
    ],
    "chapters": [],
    "provider": "local",
    "model": "gemma4",
    "error": null
  },
  "corrections": {
    "written_title": null,
    "unplaced": []
  }
}
```

</details>

<details>
<summary>Example: not ready</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "recording": {
    "id": "019b56b2-10e1-7d3e-9d3e-0f7c2c1b9a77",
    "pendant_id": "17293822569102707538",
    "storage_instance": "1733774400123",
    "first_page": 3,
    "last_page": 3,
    "started_at": null,
    "duration_ms": 840,
    "has_encrypted_audio": true,
    "transcript_status": "queued",
    "has_words": null,
    "title": null
  },
  "transcript": {
    "status": "queued",
    "language": null,
    "engine": null,
    "model": null,
    "text": "",
    "error": null,
    "again": null,
    "segments": [],
    "speakers_status": "none",
    "speakers": [],
    "lines_named": false
  },
  "summary": null,
  "corrections": {
    "written_title": null,
    "unplaced": []
  }
}
```

</details>

<details>
<summary>Example: failed</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "recording": {
    "id": "019b56b2-10e1-7d3e-9d3e-0f7c2c1b9a77",
    "pendant_id": "17293822569102707538",
    "storage_instance": "1733774400123",
    "first_page": 3,
    "last_page": 3,
    "started_at": null,
    "duration_ms": 840,
    "has_encrypted_audio": true,
    "transcript_status": "failed",
    "has_words": null,
    "title": null
  },
  "transcript": {
    "status": "failed",
    "language": null,
    "engine": null,
    "model": null,
    "text": "",
    "error": "The worker stopped without finishing it, 5 times",
    "again": null,
    "segments": [],
    "speakers_status": "none",
    "speakers": [],
    "lines_named": false
  },
  "summary": null,
  "corrections": {
    "written_title": null,
    "unplaced": []
  }
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 404

`not_found`. The server has no such thing, or nothing for it yet.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: not found</summary>

```json
{
  "error": {
    "code": "not_found",
    "message": "Not Found"
  }
}
```

</details>

#### Answer 422

`invalid_request`. The request does not have the described shape.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: invalid request</summary>

```json
{
  "error": {
    "code": "invalid_request",
    "message": "body.pages: Field required"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### GET /v1/recordings/{id}/transcript

The transcript of a recording.

Needs a device token or a browser's session.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `id` | path | [Id](#id) | yes |  |

#### Answer 200

The recording and its transcript. While `status` is `queued`, `running` or `failed`,
`text` is empty and there are no segments. `failed` comes with the reason in `error`.
Once it is `ready` it stays so while the recording grows, and `again` says how far the
words of the rest are. Only when earlier pages arrive or change, so that the words would
be at wrong times, does it start over.
`summary` is null until the transcript is ready, and for as long as nobody has chosen
a model to write it.

Who speaks is worked out after the words. While `speakers_status` is `queued`, ask
again: labels appear, and segments are cut where the speaker changes. When a recording has
grown, its earlier words keep the speakers they had until then.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `recording` | [Recording](#recording) | yes |  |
| `transcript` | [Transcript](#transcript) | yes |  |
| `summary` | [Summary](#summary) or null | yes |  |
| `corrections` | [Corrections](#corrections) | yes |  |

<details>
<summary>Example: ready</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "recording": {
    "id": "019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4",
    "pendant_id": "17293822569102707538",
    "storage_instance": "1733774400123",
    "first_page": 100,
    "last_page": 108,
    "started_at": "2026-12-24T15:04:05Z",
    "duration_ms": 11740,
    "has_encrypted_audio": false,
    "transcript_status": "ready",
    "has_words": true,
    "title": "Test recording and three reminders"
  },
  "transcript": {
    "status": "ready",
    "language": "en",
    "engine": "faster-whisper",
    "model": "small.en",
    "text": "Hello from the simulated pendant, this is a made up recording, used to test the app when no real device is connected, remember to buy coffee, call the dentist, and send the project notes on Friday.",
    "error": null,
    "again": null,
    "segments": [
      {
        "start_ms": 0,
        "end_ms": 4680,
        "said_at": "2026-12-24T15:04:05Z",
        "said_until": "2026-12-24T15:04:09Z",
        "speaker": 1,
        "text": "Hello from the simulated pendant, this is a made up recording, used to test the app",
        "words": [
          {
            "w": "Hello",
            "s": 0,
            "e": 260,
            "p": 0.88
          },
          {
            "w": "from",
            "s": 260,
            "e": 520,
            "p": 0.96
          },
          {
            "w": "the",
            "s": 520,
            "e": 660,
            "p": 0.91
          },
          {
            "w": "simulated",
            "s": 660,
            "e": 1140,
            "p": 0.94
          },
          {
            "w": "pendant,",
            "s": 1140,
            "e": 1620,
            "p": 0.9
          },
          {
            "w": "this",
            "s": 2000,
            "e": 2140,
            "p": 0.79
          },
          {
            "w": "is",
            "s": 2140,
            "e": 2320,
            "p": 1.0
          },
          {
            "w": "a",
            "s": 2320,
            "e": 2440,
            "p": 0.99
          },
          {
            "w": "made",
            "s": 2440,
            "e": 2600,
            "p": 0.95
          },
          {
            "w": "up",
            "s": 2600,
            "e": 2760,
            "p": 0.57
          },
          {
            "w": "recording,",
            "s": 2760,
            "e": 3300,
            "p": 1.0
          },
          {
            "w": "used",
            "s": 3660,
            "e": 3820,
            "p": 0.99
          },
          {
            "w": "to",
            "s": 3820,
            "e": 4060,
            "p": 1.0
          },
          {
            "w": "test",
            "s": 4060,
            "e": 4300,
            "p": 1.0
          },
          {
            "w": "the",
            "s": 4300,
            "e": 4480,
            "p": 1.0
          },
          {
            "w": "app",
            "s": 4480,
            "e": 4680,
            "p": 0.95
          }
        ],
        "heard": null
      },
      {
        "start_ms": 4680,
        "end_ms": 9800,
        "said_at": "2026-12-24T15:04:09Z",
        "said_until": "2026-12-24T15:04:14Z",
        "speaker": 1,
        "text": "when no real device is connected, remember to buy coffee, call the dentist, and send",
        "words": [
          {
            "w": "when",
            "s": 4680,
            "e": 4880,
            "p": 0.99
          },
          {
            "w": "no",
            "s": 4880,
            "e": 5020,
            "p": 0.98
          },
          {
            "w": "real",
            "s": 5020,
            "e": 5240,
            "p": 0.99
          },
          {
            "w": "device",
            "s": 5240,
            "e": 5620,
            "p": 0.98
          },
          {
            "w": "is",
            "s": 5620,
            "e": 5860,
            "p": 1.0
          },
          {
            "w": "connected,",
            "s": 5860,
            "e": 6340,
            "p": 1.0
          },
          {
            "w": "remember",
            "s": 6700,
            "e": 7020,
            "p": 0.87
          },
          {
            "w": "to",
            "s": 7020,
            "e": 7320,
            "p": 1.0
          },
          {
            "w": "buy",
            "s": 7320,
            "e": 7520,
            "p": 0.97
          },
          {
            "w": "coffee,",
            "s": 7520,
            "e": 7960,
            "p": 0.98
          },
          {
            "w": "call",
            "s": 8280,
            "e": 8480,
            "p": 0.99
          },
          {
            "w": "the",
            "s": 8480,
            "e": 8680,
            "p": 0.99
          },
          {
            "w": "dentist,",
            "s": 8680,
            "e": 8980,
            "p": 1.0
          },
          {
            "w": "and",
            "s": 9460,
            "e": 9600,
            "p": 0.99
          },
          {
            "w": "send",
            "s": 9600,
            "e": 9800,
            "p": 1.0
          }
        ],
        "heard": null
      },
      {
        "start_ms": 9800,
        "end_ms": 11240,
        "said_at": "2026-12-24T15:04:14Z",
        "said_until": "2026-12-24T15:04:16Z",
        "speaker": 1,
        "text": "the project notes on Friday.",
        "words": [
          {
            "w": "the",
            "s": 9800,
            "e": 10000,
            "p": 0.98
          },
          {
            "w": "project",
            "s": 10000,
            "e": 10360,
            "p": 0.95
          },
          {
            "w": "notes",
            "s": 10360,
            "e": 10700,
            "p": 1.0
          },
          {
            "w": "on",
            "s": 10700,
            "e": 10960,
            "p": 1.0
          },
          {
            "w": "Friday.",
            "s": 10960,
            "e": 11240,
            "p": 0.89
          }
        ],
        "heard": null
      }
    ],
    "speakers_status": "ready",
    "speakers": [
      {
        "number": 1,
        "person": null
      }
    ],
    "lines_named": false
  },
  "summary": {
    "status": "ready",
    "title": "Test recording and three reminders",
    "summary": "A made-up recording used to test the app without a real device. It ends with three reminders: buy coffee, call the dentist and send the project notes on Friday.",
    "action_items": [
      {
        "text": "Buy coffee",
        "start_ms": 7320,
        "end_ms": 7960,
        "said_at": "2026-12-24T15:04:12Z",
        "said_until": "2026-12-24T15:04:12Z"
      },
      {
        "text": "Call the dentist",
        "start_ms": 8280,
        "end_ms": 8980,
        "said_at": "2026-12-24T15:04:13Z",
        "said_until": "2026-12-24T15:04:13Z"
      },
      {
        "text": "Send the project notes on Friday",
        "start_ms": 9600,
        "end_ms": 11240,
        "said_at": "2026-12-24T15:04:14Z",
        "said_until": "2026-12-24T15:04:16Z"
      }
    ],
    "chapters": [],
    "provider": "local",
    "model": "gemma4",
    "error": null
  },
  "corrections": {
    "written_title": null,
    "unplaced": []
  }
}
```

</details>

<details>
<summary>Example: not ready</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "recording": {
    "id": "019b56b2-10e1-7d3e-9d3e-0f7c2c1b9a77",
    "pendant_id": "17293822569102707538",
    "storage_instance": "1733774400123",
    "first_page": 3,
    "last_page": 3,
    "started_at": null,
    "duration_ms": 840,
    "has_encrypted_audio": true,
    "transcript_status": "queued",
    "has_words": null,
    "title": null
  },
  "transcript": {
    "status": "queued",
    "language": null,
    "engine": null,
    "model": null,
    "text": "",
    "error": null,
    "again": null,
    "segments": [],
    "speakers_status": "none",
    "speakers": [],
    "lines_named": false
  },
  "summary": null,
  "corrections": {
    "written_title": null,
    "unplaced": []
  }
}
```

</details>

<details>
<summary>Example: failed</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "recording": {
    "id": "019b56b2-10e1-7d3e-9d3e-0f7c2c1b9a77",
    "pendant_id": "17293822569102707538",
    "storage_instance": "1733774400123",
    "first_page": 3,
    "last_page": 3,
    "started_at": null,
    "duration_ms": 840,
    "has_encrypted_audio": true,
    "transcript_status": "failed",
    "has_words": null,
    "title": null
  },
  "transcript": {
    "status": "failed",
    "language": null,
    "engine": null,
    "model": null,
    "text": "",
    "error": "The worker stopped without finishing it, 5 times",
    "again": null,
    "segments": [],
    "speakers_status": "none",
    "speakers": [],
    "lines_named": false
  },
  "summary": null,
  "corrections": {
    "written_title": null,
    "unplaced": []
  }
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 404

`not_found`. The server has no such thing, or nothing for it yet.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: not found</summary>

```json
{
  "error": {
    "code": "not_found",
    "message": "Not Found"
  }
}
```

</details>

#### Answer 422

`invalid_request`. The request does not have the described shape.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: invalid request</summary>

```json
{
  "error": {
    "code": "invalid_request",
    "message": "body.pages: Field required"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### POST /v1/recordings/{id}/transcript

Transcribe a recording once more, with the engine and the vocabulary of now.

Needs a device token or a browser's session.

A finished transcript stays as it is until the new one replaces it, and `again` says how
that goes. One that failed is tried again. One that is still `queued` or `running` is left
alone. New recordings come first, so this can take a while.

The new transcript has other segments, and its speakers and summary are worked out again.
People who were named are recognized by their voice. What the owner corrected is put back
where the same moment is found, and `corrections.unplaced` lists the rest.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `id` | path | [Id](#id) | yes |  |

#### Answer 202

The recording and the transcript it has for now.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `recording` | [Recording](#recording) | yes |  |
| `transcript` | [Transcript](#transcript) | yes |  |
| `summary` | [Summary](#summary) or null | yes |  |
| `corrections` | [Corrections](#corrections) | yes |  |

<details>
<summary>Example: again</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "recording": {
    "id": "019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4",
    "pendant_id": "17293822569102707538",
    "storage_instance": "1733774400123",
    "first_page": 100,
    "last_page": 108,
    "started_at": "2026-12-24T15:04:05Z",
    "duration_ms": 11740,
    "has_encrypted_audio": false,
    "transcript_status": "ready",
    "has_words": true,
    "title": "Test recording and three reminders"
  },
  "transcript": {
    "status": "ready",
    "language": "en",
    "engine": "faster-whisper",
    "model": "small.en",
    "text": "Hello from the simulated pendant, this is a made up recording, used to test the app when no real device is connected, remember to buy coffee, call the dentist, and send the project notes on Friday.",
    "error": null,
    "again": "queued",
    "segments": [
      {
        "start_ms": 0,
        "end_ms": 4680,
        "said_at": "2026-12-24T15:04:05Z",
        "said_until": "2026-12-24T15:04:09Z",
        "speaker": 1,
        "text": "Hello from the simulated pendant, this is a made up recording, used to test the app",
        "words": [
          {
            "w": "Hello",
            "s": 0,
            "e": 260,
            "p": 0.88
          },
          {
            "w": "from",
            "s": 260,
            "e": 520,
            "p": 0.96
          },
          {
            "w": "the",
            "s": 520,
            "e": 660,
            "p": 0.91
          },
          {
            "w": "simulated",
            "s": 660,
            "e": 1140,
            "p": 0.94
          },
          {
            "w": "pendant,",
            "s": 1140,
            "e": 1620,
            "p": 0.9
          },
          {
            "w": "this",
            "s": 2000,
            "e": 2140,
            "p": 0.79
          },
          {
            "w": "is",
            "s": 2140,
            "e": 2320,
            "p": 1.0
          },
          {
            "w": "a",
            "s": 2320,
            "e": 2440,
            "p": 0.99
          },
          {
            "w": "made",
            "s": 2440,
            "e": 2600,
            "p": 0.95
          },
          {
            "w": "up",
            "s": 2600,
            "e": 2760,
            "p": 0.57
          },
          {
            "w": "recording,",
            "s": 2760,
            "e": 3300,
            "p": 1.0
          },
          {
            "w": "used",
            "s": 3660,
            "e": 3820,
            "p": 0.99
          },
          {
            "w": "to",
            "s": 3820,
            "e": 4060,
            "p": 1.0
          },
          {
            "w": "test",
            "s": 4060,
            "e": 4300,
            "p": 1.0
          },
          {
            "w": "the",
            "s": 4300,
            "e": 4480,
            "p": 1.0
          },
          {
            "w": "app",
            "s": 4480,
            "e": 4680,
            "p": 0.95
          }
        ],
        "heard": null
      },
      {
        "start_ms": 4680,
        "end_ms": 9800,
        "said_at": "2026-12-24T15:04:09Z",
        "said_until": "2026-12-24T15:04:14Z",
        "speaker": 1,
        "text": "when no real device is connected, remember to buy coffee, call the dentist, and send",
        "words": [
          {
            "w": "when",
            "s": 4680,
            "e": 4880,
            "p": 0.99
          },
          {
            "w": "no",
            "s": 4880,
            "e": 5020,
            "p": 0.98
          },
          {
            "w": "real",
            "s": 5020,
            "e": 5240,
            "p": 0.99
          },
          {
            "w": "device",
            "s": 5240,
            "e": 5620,
            "p": 0.98
          },
          {
            "w": "is",
            "s": 5620,
            "e": 5860,
            "p": 1.0
          },
          {
            "w": "connected,",
            "s": 5860,
            "e": 6340,
            "p": 1.0
          },
          {
            "w": "remember",
            "s": 6700,
            "e": 7020,
            "p": 0.87
          },
          {
            "w": "to",
            "s": 7020,
            "e": 7320,
            "p": 1.0
          },
          {
            "w": "buy",
            "s": 7320,
            "e": 7520,
            "p": 0.97
          },
          {
            "w": "coffee,",
            "s": 7520,
            "e": 7960,
            "p": 0.98
          },
          {
            "w": "call",
            "s": 8280,
            "e": 8480,
            "p": 0.99
          },
          {
            "w": "the",
            "s": 8480,
            "e": 8680,
            "p": 0.99
          },
          {
            "w": "dentist,",
            "s": 8680,
            "e": 8980,
            "p": 1.0
          },
          {
            "w": "and",
            "s": 9460,
            "e": 9600,
            "p": 0.99
          },
          {
            "w": "send",
            "s": 9600,
            "e": 9800,
            "p": 1.0
          }
        ],
        "heard": null
      },
      {
        "start_ms": 9800,
        "end_ms": 11240,
        "said_at": "2026-12-24T15:04:14Z",
        "said_until": "2026-12-24T15:04:16Z",
        "speaker": 1,
        "text": "the project notes on Friday.",
        "words": [
          {
            "w": "the",
            "s": 9800,
            "e": 10000,
            "p": 0.98
          },
          {
            "w": "project",
            "s": 10000,
            "e": 10360,
            "p": 0.95
          },
          {
            "w": "notes",
            "s": 10360,
            "e": 10700,
            "p": 1.0
          },
          {
            "w": "on",
            "s": 10700,
            "e": 10960,
            "p": 1.0
          },
          {
            "w": "Friday.",
            "s": 10960,
            "e": 11240,
            "p": 0.89
          }
        ],
        "heard": null
      }
    ],
    "speakers_status": "ready",
    "speakers": [
      {
        "number": 1,
        "person": null
      }
    ],
    "lines_named": false
  },
  "summary": {
    "status": "ready",
    "title": "Test recording and three reminders",
    "summary": "A made-up recording used to test the app without a real device. It ends with three reminders: buy coffee, call the dentist and send the project notes on Friday.",
    "action_items": [
      {
        "text": "Buy coffee",
        "start_ms": 7320,
        "end_ms": 7960,
        "said_at": "2026-12-24T15:04:12Z",
        "said_until": "2026-12-24T15:04:12Z"
      },
      {
        "text": "Call the dentist",
        "start_ms": 8280,
        "end_ms": 8980,
        "said_at": "2026-12-24T15:04:13Z",
        "said_until": "2026-12-24T15:04:13Z"
      },
      {
        "text": "Send the project notes on Friday",
        "start_ms": 9600,
        "end_ms": 11240,
        "said_at": "2026-12-24T15:04:14Z",
        "said_until": "2026-12-24T15:04:16Z"
      }
    ],
    "chapters": [],
    "provider": "local",
    "model": "gemma4",
    "error": null
  },
  "corrections": {
    "written_title": null,
    "unplaced": []
  }
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 404

`not_found`. The server has no such thing, or nothing for it yet.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: not found</summary>

```json
{
  "error": {
    "code": "not_found",
    "message": "Not Found"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### PUT /v1/recordings/{id}/lines

Correct what was heard.

Needs a device token or a browser's session.

Gives lines of the transcript the owner's words, all of them or none. Words that stay keep
their times, and the new ones get the time of those they replace. The transcript, search,
answers, tools and exports have the owner's words from now on. The summary is written again
about a minute later, and the old one stays until then.

`heard` in the segment keeps what the engine heard. Sending that as `text` undoes the
correction, and sending `was` and `text` the other way around undoes this request.

A correction stays when the recording gets longer or its transcript is made again: it is put
back where the same moment is found.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `id` | path | [Id](#id) | yes |  |

#### Request

Sent as `application/json`.

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `lines` | array of [CorrectedLine](#correctedline) | yes | 1 to 10000 segments of the transcript, each of them once. At most 10000 items. |

<details>
<summary>Example: pendant</summary>

```json
{
  "lines": [
    {
      "start_ms": 0,
      "number": 1,
      "count": 1,
      "was": "Hello from the stimulated pendant, this is a made up recording, used to test the app",
      "text": "Hello from the simulated pendant, this is a made up recording, used to test the app"
    }
  ]
}
```

</details>

#### Answer 200

The recording and its transcript, with the owner's words in it.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `recording` | [Recording](#recording) | yes |  |
| `transcript` | [Transcript](#transcript) | yes |  |
| `summary` | [Summary](#summary) or null | yes |  |
| `corrections` | [Corrections](#corrections) | yes |  |
| `same_words` | object | yes | In which other lines of this transcript the same words are wrong, after a request with one line. Send `lines` as they are to correct those too. |
| `same_words.words` | array of object | yes | What was wrong in the line. Empty if a word was only missing or too many, because that says nothing about other lines. |
| `same_words.words[].heard` | string | yes |  |
| `same_words.words[].corrected` | string | yes |  |
| `same_words.lines` | array of [CorrectedLine](#correctedline) | yes |  |

<details>
<summary>Example: corrected</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "recording": {
    "id": "019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4",
    "pendant_id": "17293822569102707538",
    "storage_instance": "1733774400123",
    "first_page": 100,
    "last_page": 108,
    "started_at": "2026-12-24T15:04:05Z",
    "duration_ms": 11740,
    "has_encrypted_audio": false,
    "transcript_status": "ready",
    "has_words": true,
    "title": "Test recording and three reminders"
  },
  "transcript": {
    "status": "ready",
    "language": "en",
    "engine": "faster-whisper",
    "model": "small.en",
    "text": "Hello from the simulated pendant, this is a made up recording, used to test the app when no real device is connected, remember to buy coffee, call the dentist, and send the project notes on Friday.",
    "error": null,
    "again": null,
    "segments": [
      {
        "start_ms": 0,
        "end_ms": 4680,
        "said_at": "2026-12-24T15:04:05Z",
        "said_until": "2026-12-24T15:04:09Z",
        "speaker": 1,
        "text": "Hello from the simulated pendant, this is a made up recording, used to test the app",
        "words": [
          {
            "w": "Hello",
            "s": 0,
            "e": 260,
            "p": 0.88
          },
          {
            "w": "from",
            "s": 260,
            "e": 520,
            "p": 0.96
          },
          {
            "w": "the",
            "s": 520,
            "e": 660,
            "p": 0.91
          },
          {
            "w": "simulated",
            "s": 660,
            "e": 1140,
            "p": 1
          },
          {
            "w": "pendant,",
            "s": 1140,
            "e": 1620,
            "p": 0.9
          },
          {
            "w": "this",
            "s": 2000,
            "e": 2140,
            "p": 0.79
          },
          {
            "w": "is",
            "s": 2140,
            "e": 2320,
            "p": 1.0
          },
          {
            "w": "a",
            "s": 2320,
            "e": 2440,
            "p": 0.99
          },
          {
            "w": "made",
            "s": 2440,
            "e": 2600,
            "p": 0.95
          },
          {
            "w": "up",
            "s": 2600,
            "e": 2760,
            "p": 0.57
          },
          {
            "w": "recording,",
            "s": 2760,
            "e": 3300,
            "p": 1.0
          },
          {
            "w": "used",
            "s": 3660,
            "e": 3820,
            "p": 0.99
          },
          {
            "w": "to",
            "s": 3820,
            "e": 4060,
            "p": 1.0
          },
          {
            "w": "test",
            "s": 4060,
            "e": 4300,
            "p": 1.0
          },
          {
            "w": "the",
            "s": 4300,
            "e": 4480,
            "p": 1.0
          },
          {
            "w": "app",
            "s": 4480,
            "e": 4680,
            "p": 0.95
          }
        ],
        "heard": "Hello from the stimulated pendant, this is a made up recording, used to test the app"
      },
      {
        "start_ms": 4680,
        "end_ms": 9800,
        "said_at": "2026-12-24T15:04:09Z",
        "said_until": "2026-12-24T15:04:14Z",
        "speaker": 1,
        "text": "when no real device is connected, remember to buy coffee, call the dentist, and send",
        "words": [
          {
            "w": "when",
            "s": 4680,
            "e": 4880,
            "p": 0.99
          },
          {
            "w": "no",
            "s": 4880,
            "e": 5020,
            "p": 0.98
          },
          {
            "w": "real",
            "s": 5020,
            "e": 5240,
            "p": 0.99
          },
          {
            "w": "device",
            "s": 5240,
            "e": 5620,
            "p": 0.98
          },
          {
            "w": "is",
            "s": 5620,
            "e": 5860,
            "p": 1.0
          },
          {
            "w": "connected,",
            "s": 5860,
            "e": 6340,
            "p": 1.0
          },
          {
            "w": "remember",
            "s": 6700,
            "e": 7020,
            "p": 0.87
          },
          {
            "w": "to",
            "s": 7020,
            "e": 7320,
            "p": 1.0
          },
          {
            "w": "buy",
            "s": 7320,
            "e": 7520,
            "p": 0.97
          },
          {
            "w": "coffee,",
            "s": 7520,
            "e": 7960,
            "p": 0.98
          },
          {
            "w": "call",
            "s": 8280,
            "e": 8480,
            "p": 0.99
          },
          {
            "w": "the",
            "s": 8480,
            "e": 8680,
            "p": 0.99
          },
          {
            "w": "dentist,",
            "s": 8680,
            "e": 8980,
            "p": 1.0
          },
          {
            "w": "and",
            "s": 9460,
            "e": 9600,
            "p": 0.99
          },
          {
            "w": "send",
            "s": 9600,
            "e": 9800,
            "p": 1.0
          }
        ],
        "heard": null
      },
      {
        "start_ms": 9800,
        "end_ms": 11240,
        "said_at": "2026-12-24T15:04:14Z",
        "said_until": "2026-12-24T15:04:16Z",
        "speaker": 1,
        "text": "the project notes on Friday.",
        "words": [
          {
            "w": "the",
            "s": 9800,
            "e": 10000,
            "p": 0.98
          },
          {
            "w": "project",
            "s": 10000,
            "e": 10360,
            "p": 0.95
          },
          {
            "w": "notes",
            "s": 10360,
            "e": 10700,
            "p": 1.0
          },
          {
            "w": "on",
            "s": 10700,
            "e": 10960,
            "p": 1.0
          },
          {
            "w": "Friday.",
            "s": 10960,
            "e": 11240,
            "p": 0.89
          }
        ],
        "heard": null
      }
    ],
    "speakers_status": "ready",
    "speakers": [
      {
        "number": 1,
        "person": null
      }
    ],
    "lines_named": false
  },
  "summary": {
    "status": "queued",
    "title": "Test recording and three reminders",
    "summary": "A made-up recording used to test the app without a real device. It ends with three reminders: buy coffee, call the dentist and send the project notes on Friday.",
    "action_items": [
      {
        "text": "Buy coffee",
        "start_ms": 7320,
        "end_ms": 7960,
        "said_at": "2026-12-24T15:04:12Z",
        "said_until": "2026-12-24T15:04:12Z"
      },
      {
        "text": "Call the dentist",
        "start_ms": 8280,
        "end_ms": 8980,
        "said_at": "2026-12-24T15:04:13Z",
        "said_until": "2026-12-24T15:04:13Z"
      },
      {
        "text": "Send the project notes on Friday",
        "start_ms": 9600,
        "end_ms": 11240,
        "said_at": "2026-12-24T15:04:14Z",
        "said_until": "2026-12-24T15:04:16Z"
      }
    ],
    "chapters": [],
    "provider": "local",
    "model": "gemma4",
    "error": null
  },
  "corrections": {
    "written_title": "Recording test with three reminders",
    "unplaced": [
      {
        "id": "019b56c1-7a20-7c11-9d3e-52b1f0c4a6d8",
        "kind": "words",
        "start_ms": 9940,
        "end_ms": 10360,
        "said_at": "2026-12-24T15:04:14Z",
        "said_until": "2026-12-24T15:04:15Z",
        "heard": "product",
        "corrected": "budget",
        "heard_before": "a",
        "heard_after": "note"
      }
    ]
  },
  "same_words": {
    "words": [
      {
        "heard": "stimulated",
        "corrected": "simulated"
      }
    ],
    "lines": []
  }
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 404

`not_found`. The server has no such thing, or nothing for it yet.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: not found</summary>

```json
{
  "error": {
    "code": "not_found",
    "message": "Not Found"
  }
}
```

</details>

#### Answer 409

`transcript_changed`. The transcript has no such segment, it doesn't say `was` by now, or
more or fewer than `count` begin then. Nothing was corrected. Read the transcript again
first.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: changed</summary>

```json
{
  "error": {
    "code": "transcript_changed",
    "message": "The transcript has changed since. Read it again first."
  }
}
```

</details>

#### Answer 413

`too_large`. Send fewer pages at a time.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: too large</summary>

```json
{
  "error": {
    "code": "too_large",
    "message": "Send at most 256 pages and 4 MiB at a time."
  }
}
```

</details>

#### Answer 422

`invalid_request`. The request does not have the described shape.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: invalid request</summary>

```json
{
  "error": {
    "code": "invalid_request",
    "message": "body.pages: Field required"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### PUT /v1/recordings/{id}/lines/speaker

Say who said single lines.

Needs a device token or a browser's session.

For lines that got the wrong speaker, all of them or none. Only these change: the speaker they
had keeps every other line, and no voice is learned from them.

The name of someone in `/v1/people` means that person, whatever its capitals. Any other name
adds a person, whose voice the server doesn't know yet. Null takes the name off and gives no
other, so `speaker` is null in these segments.

This stays when the recording gets longer, is labeled again or its transcript is made again. The
last request for a line counts, whether it was this one or the name of its whole speaker. The
summary is written again about a minute later, because action items are found in what the owner
said. The old one stays until then.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `id` | path | [Id](#id) | yes |  |

#### Request

Sent as `application/json`.

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `lines` | array of [SeenLine](#seenline) | yes | 1 to 10000 segments of the transcript, each of them once. At most 10000 items. |
| `name` | [PersonName](#personname) or null | yes |  |

<details>
<summary>Example: named</summary>

```json
{
  "lines": [
    {
      "start_ms": 22440,
      "number": 1,
      "count": 1,
      "text": "Good idea. I will write both of them down so that I do not forget."
    }
  ],
  "name": "Ben"
}
```

</details>

<details>
<summary>Example: taken off</summary>

```json
{
  "lines": [
    {
      "start_ms": 4440,
      "number": 1,
      "count": 1,
      "text": "I did thank you. The new bed is much better than the old one we had."
    },
    {
      "start_ms": 12600,
      "number": 1,
      "count": 1,
      "text": "Coffee sounds great. I have to call the plumber today because the kitchen sink is leaking again."
    }
  ],
  "name": null
}
```

</details>

#### Answer 200

The recording and its transcript, with these lines changed.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `recording` | [Recording](#recording) | yes |  |
| `transcript` | [Transcript](#transcript) | yes |  |
| `summary` | [Summary](#summary) or null | yes |  |
| `corrections` | [Corrections](#corrections) | yes |  |

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 404

`not_found`. The server has no such thing, or nothing for it yet.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: not found</summary>

```json
{
  "error": {
    "code": "not_found",
    "message": "Not Found"
  }
}
```

</details>

#### Answer 409

`transcript_changed`. The transcript has no such segment, it doesn't say `text` by now, or
more or fewer than `count` begin then. No line was changed. Read the transcript again first.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: changed</summary>

```json
{
  "error": {
    "code": "transcript_changed",
    "message": "The transcript has changed since. Read it again first."
  }
}
```

</details>

#### Answer 413

`too_large`. Send fewer pages at a time.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: too large</summary>

```json
{
  "error": {
    "code": "too_large",
    "message": "Send at most 256 pages and 4 MiB at a time."
  }
}
```

</details>

#### Answer 422

`invalid_request`. The request does not have the described shape.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: invalid request</summary>

```json
{
  "error": {
    "code": "invalid_request",
    "message": "body.pages: Field required"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### PUT /v1/recordings/{id}/title

Correct a recording's title.

Needs a device token or a browser's session.

The model never writes over the owner's title, also when the recording gets longer or its
summary is written again. `corrections.written_title` is what the model calls it. If the
summary is gone and no model is on, that is the last title the model wrote, and the recording
gets it back when the owner takes theirs back.

A title that says the same as the model's is the owner's too, so it also stays when the model
writes another.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `id` | path | [Id](#id) | yes |  |

#### Request

Sent as `application/json`.

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `was` | string or null | yes | The owner's title until now, or null while the recording has the model's, which is when `corrections.written_title` is null. If it has changed since, for example on another device, nothing is corrected. At most 200 characters. |
| `title` | string or null | yes | Null gives the recording the model's title again. At least 1 character, at most 200 characters. |

<details>
<summary>Example: reminders</summary>

```json
{
  "was": null,
  "title": "Test recording and three reminders"
}
```

</details>

#### Answer 200

The recording and its transcript, with the title in it.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `recording` | [Recording](#recording) | yes |  |
| `transcript` | [Transcript](#transcript) | yes |  |
| `summary` | [Summary](#summary) or null | yes |  |
| `corrections` | [Corrections](#corrections) | yes |  |

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 404

`not_found`. The server has no such thing, or nothing for it yet.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: not found</summary>

```json
{
  "error": {
    "code": "not_found",
    "message": "Not Found"
  }
}
```

</details>

#### Answer 409

- `title_changed`: the owner's title is not `was`. Read the recording again first.
- `no_title`: no model has written a title for it, so there is none to correct.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: changed</summary>

```json
{
  "error": {
    "code": "title_changed",
    "message": "The title has changed since. Read it again first."
  }
}
```

</details>

#### Answer 413

`too_large`. Send fewer pages at a time.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: too large</summary>

```json
{
  "error": {
    "code": "too_large",
    "message": "Send at most 256 pages and 4 MiB at a time."
  }
}
```

</details>

#### Answer 422

`invalid_request`. The request does not have the described shape.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: invalid request</summary>

```json
{
  "error": {
    "code": "invalid_request",
    "message": "body.pages: Field required"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### DELETE /v1/recordings/{id}/corrections/{correction_id}

Forget a correction that no longer fits.

Needs a device token or a browser's session.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `id` | path | [Id](#id) | yes |  |
| `correction_id` | path | [Id](#id) | yes | The `id` of one in `corrections.unplaced`. |

#### Answer 200

The recording and its transcript, without it.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `recording` | [Recording](#recording) | yes |  |
| `transcript` | [Transcript](#transcript) | yes |  |
| `summary` | [Summary](#summary) or null | yes |  |
| `corrections` | [Corrections](#corrections) | yes |  |

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 404

`not_found`. The server has no such thing, or nothing for it yet.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: not found</summary>

```json
{
  "error": {
    "code": "not_found",
    "message": "Not Found"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### GET /v1/vocabulary

The words the server should know, such as names.

Needs a device token or a browser's session.

#### Answer 200

The list, most important first.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `words` | [Vocabulary](#vocabulary) | yes |  |

<details>
<summary>Example: vocabulary</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "words": ["Tavrin", "Oskeva Lane", "Kubernetes"]
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### PUT /v1/vocabulary

Replace the list.

Needs a device token or a browser's session.

Counts for recordings transcribed from now on. To use it on an older one, ask for its
transcript again.

#### Request

Sent as `application/json`.

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `words` | [Vocabulary](#vocabulary) | yes |  |

<details>
<summary>Example: vocabulary</summary>

```json
{
  "words": ["Tavrin", "Oskeva Lane", "Kubernetes"]
}
```

</details>

#### Answer 200

The list, most important first.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `words` | [Vocabulary](#vocabulary) | yes |  |

<details>
<summary>Example: vocabulary</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "words": ["Tavrin", "Oskeva Lane", "Kubernetes"]
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 413

`too_large`. Send fewer pages at a time.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: too large</summary>

```json
{
  "error": {
    "code": "too_large",
    "message": "Send at most 256 pages and 4 MiB at a time."
  }
}
```

</details>

#### Answer 422

`invalid_request`. The request does not have the described shape.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: invalid request</summary>

```json
{
  "error": {
    "code": "invalid_request",
    "message": "body.pages: Field required"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### PUT /v1/recordings/{id}/speakers/{number}

Say who a speaker is.

Needs a device token or a browser's session.

The name of someone in `/v1/people` means that person, whatever its capitals. Any other
name adds a person. The server learns their voice, and the name appears wherever it
hears that voice: in recordings it already has and in later ones. In this recording it
stays on what this speaker says, also when the recording gets longer and is labeled again.
`PUT /v1/recordings/{id}/lines/speaker` is for only some of their lines.

If the speaker had been taken for someone else, only this recording changes at once. The
voice is learned a little later, when the worker has listened to it again.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `id` | path | [Id](#id) | yes |  |
| `number` | path | integer | yes | The speaker's `number` in the transcript. At least 1. |

#### Request

Sent as `application/json`.

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `name` | [PersonName](#personname) | yes |  |

<details>
<summary>Example: anna</summary>

```json
{
  "name": "Anna"
}
```

</details>

#### Answer 200

The recording and its transcript, with the name in it.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `recording` | [Recording](#recording) | yes |  |
| `transcript` | [Transcript](#transcript) | yes |  |
| `summary` | [Summary](#summary) or null | yes |  |
| `corrections` | [Corrections](#corrections) | yes |  |

<details>
<summary>Example: named</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "recording": {
    "id": "019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a5",
    "pendant_id": "17293822569102707538",
    "storage_instance": "1733774400123",
    "first_page": 100,
    "last_page": 118,
    "started_at": "2026-12-24T15:04:05Z",
    "duration_ms": 26500,
    "has_encrypted_audio": false,
    "transcript_status": "ready",
    "has_words": true,
    "title": null
  },
  "transcript": {
    "status": "ready",
    "language": "en",
    "engine": "faster-whisper",
    "model": "small",
    "text": "Good morning. Did you sleep well after the long drive back from the lake? I did thank you. The new bed is much better than the old one we had. That is good to hear. I am making coffee now and there is bread on the table. Coffee sounds great. I have to call the plumber today because the kitchen sink is leaking again. Ask him about the garden tap as well. It has been dripping since last week. Good idea. I will write both of them down so that I do not forget.",
    "error": null,
    "again": null,
    "segments": [
      {
        "start_ms": 0,
        "end_ms": 3940,
        "said_at": "2026-12-24T15:04:05Z",
        "said_until": "2026-12-24T15:04:08Z",
        "speaker": 1,
        "text": "Good morning. Did you sleep well after the long drive back from the lake?",
        "words": [
          {
            "w": "Good",
            "s": 0,
            "e": 420,
            "p": 0.93
          },
          {
            "w": "morning.",
            "s": 420,
            "e": 760,
            "p": 0.91
          },
          {
            "w": "Did",
            "s": 1220,
            "e": 1320,
            "p": 0.99
          },
          {
            "w": "you",
            "s": 1320,
            "e": 1460,
            "p": 1.0
          },
          {
            "w": "sleep",
            "s": 1460,
            "e": 1640,
            "p": 1.0
          },
          {
            "w": "well",
            "s": 1640,
            "e": 1960,
            "p": 1.0
          },
          {
            "w": "after",
            "s": 1960,
            "e": 2300,
            "p": 1.0
          },
          {
            "w": "the",
            "s": 2300,
            "e": 2460,
            "p": 0.99
          },
          {
            "w": "long",
            "s": 2460,
            "e": 2680,
            "p": 1.0
          },
          {
            "w": "drive",
            "s": 2680,
            "e": 3000,
            "p": 1.0
          },
          {
            "w": "back",
            "s": 3000,
            "e": 3360,
            "p": 0.99
          },
          {
            "w": "from",
            "s": 3360,
            "e": 3600,
            "p": 1.0
          },
          {
            "w": "the",
            "s": 3600,
            "e": 3720,
            "p": 1.0
          },
          {
            "w": "lake?",
            "s": 3720,
            "e": 3940,
            "p": 0.98
          }
        ],
        "heard": null
      },
      {
        "start_ms": 4440,
        "end_ms": 8040,
        "said_at": "2026-12-24T15:04:09Z",
        "said_until": "2026-12-24T15:04:13Z",
        "speaker": 2,
        "text": "I did thank you. The new bed is much better than the old one we had.",
        "words": [
          {
            "w": "I",
            "s": 4440,
            "e": 4640,
            "p": 0.99
          },
          {
            "w": "did",
            "s": 4640,
            "e": 4860,
            "p": 1.0
          },
          {
            "w": "thank",
            "s": 4860,
            "e": 5160,
            "p": 0.39
          },
          {
            "w": "you.",
            "s": 5160,
            "e": 5460,
            "p": 1.0
          },
          {
            "w": "The",
            "s": 5740,
            "e": 5820,
            "p": 0.99
          },
          {
            "w": "new",
            "s": 5820,
            "e": 5940,
            "p": 1.0
          },
          {
            "w": "bed",
            "s": 5940,
            "e": 6180,
            "p": 1.0
          },
          {
            "w": "is",
            "s": 6180,
            "e": 6360,
            "p": 1.0
          },
          {
            "w": "much",
            "s": 6360,
            "e": 6560,
            "p": 1.0
          },
          {
            "w": "better",
            "s": 6560,
            "e": 6860,
            "p": 1.0
          },
          {
            "w": "than",
            "s": 6860,
            "e": 7080,
            "p": 1.0
          },
          {
            "w": "the",
            "s": 7080,
            "e": 7200,
            "p": 1.0
          },
          {
            "w": "old",
            "s": 7200,
            "e": 7380,
            "p": 1.0
          },
          {
            "w": "one",
            "s": 7380,
            "e": 7560,
            "p": 1.0
          },
          {
            "w": "we",
            "s": 7560,
            "e": 7720,
            "p": 0.99
          },
          {
            "w": "had.",
            "s": 7720,
            "e": 8040,
            "p": 1.0
          }
        ],
        "heard": null
      },
      {
        "start_ms": 8580,
        "end_ms": 12160,
        "said_at": "2026-12-24T15:04:13Z",
        "said_until": "2026-12-24T15:04:17Z",
        "speaker": 1,
        "text": "That is good to hear. I am making coffee now and there is bread on the table.",
        "words": [
          {
            "w": "That",
            "s": 8580,
            "e": 8720,
            "p": 0.99
          },
          {
            "w": "is",
            "s": 8720,
            "e": 8860,
            "p": 0.99
          },
          {
            "w": "good",
            "s": 8860,
            "e": 9060,
            "p": 1.0
          },
          {
            "w": "to",
            "s": 9060,
            "e": 9220,
            "p": 1.0
          },
          {
            "w": "hear.",
            "s": 9220,
            "e": 9420,
            "p": 1.0
          },
          {
            "w": "I",
            "s": 9820,
            "e": 9920,
            "p": 1.0
          },
          {
            "w": "am",
            "s": 9920,
            "e": 10020,
            "p": 0.96
          },
          {
            "w": "making",
            "s": 10020,
            "e": 10240,
            "p": 1.0
          },
          {
            "w": "coffee",
            "s": 10240,
            "e": 10580,
            "p": 1.0
          },
          {
            "w": "now",
            "s": 10580,
            "e": 10900,
            "p": 1.0
          },
          {
            "w": "and",
            "s": 10900,
            "e": 11140,
            "p": 0.52
          },
          {
            "w": "there",
            "s": 11140,
            "e": 11280,
            "p": 1.0
          },
          {
            "w": "is",
            "s": 11280,
            "e": 11400,
            "p": 0.98
          },
          {
            "w": "bread",
            "s": 11400,
            "e": 11600,
            "p": 1.0
          },
          {
            "w": "on",
            "s": 11600,
            "e": 11760,
            "p": 1.0
          },
          {
            "w": "the",
            "s": 11760,
            "e": 11880,
            "p": 1.0
          },
          {
            "w": "table.",
            "s": 11880,
            "e": 12160,
            "p": 1.0
          }
        ],
        "heard": null
      },
      {
        "start_ms": 12600,
        "end_ms": 17460,
        "said_at": "2026-12-24T15:04:17Z",
        "said_until": "2026-12-24T15:04:22Z",
        "speaker": 2,
        "text": "Coffee sounds great. I have to call the plumber today because the kitchen sink is leaking again.",
        "words": [
          {
            "w": "Coffee",
            "s": 12600,
            "e": 12980,
            "p": 0.99
          },
          {
            "w": "sounds",
            "s": 12980,
            "e": 13300,
            "p": 1.0
          },
          {
            "w": "great.",
            "s": 13300,
            "e": 13660,
            "p": 1.0
          },
          {
            "w": "I",
            "s": 14000,
            "e": 14120,
            "p": 1.0
          },
          {
            "w": "have",
            "s": 14120,
            "e": 14260,
            "p": 1.0
          },
          {
            "w": "to",
            "s": 14260,
            "e": 14360,
            "p": 1.0
          },
          {
            "w": "call",
            "s": 14360,
            "e": 14540,
            "p": 1.0
          },
          {
            "w": "the",
            "s": 14540,
            "e": 14680,
            "p": 1.0
          },
          {
            "w": "plumber",
            "s": 14680,
            "e": 14920,
            "p": 0.99
          },
          {
            "w": "today",
            "s": 14920,
            "e": 15300,
            "p": 1.0
          },
          {
            "w": "because",
            "s": 15300,
            "e": 15740,
            "p": 0.63
          },
          {
            "w": "the",
            "s": 15740,
            "e": 15980,
            "p": 1.0
          },
          {
            "w": "kitchen",
            "s": 15980,
            "e": 16240,
            "p": 0.98
          },
          {
            "w": "sink",
            "s": 16240,
            "e": 16580,
            "p": 1.0
          },
          {
            "w": "is",
            "s": 16580,
            "e": 16840,
            "p": 1.0
          },
          {
            "w": "leaking",
            "s": 16840,
            "e": 17060,
            "p": 1.0
          },
          {
            "w": "again.",
            "s": 17060,
            "e": 17460,
            "p": 1.0
          }
        ],
        "heard": null
      },
      {
        "start_ms": 18040,
        "end_ms": 21900,
        "said_at": "2026-12-24T15:04:23Z",
        "said_until": "2026-12-24T15:04:26Z",
        "speaker": 1,
        "text": "Ask him about the garden tap as well. It has been dripping since last week.",
        "words": [
          {
            "w": "Ask",
            "s": 18040,
            "e": 18340,
            "p": 0.99
          },
          {
            "w": "him",
            "s": 18340,
            "e": 18480,
            "p": 1.0
          },
          {
            "w": "about",
            "s": 18480,
            "e": 18660,
            "p": 1.0
          },
          {
            "w": "the",
            "s": 18660,
            "e": 18820,
            "p": 0.99
          },
          {
            "w": "garden",
            "s": 18820,
            "e": 19100,
            "p": 0.95
          },
          {
            "w": "tap",
            "s": 19100,
            "e": 19440,
            "p": 0.99
          },
          {
            "w": "as",
            "s": 19440,
            "e": 19680,
            "p": 0.96
          },
          {
            "w": "well.",
            "s": 19680,
            "e": 19940,
            "p": 1.0
          },
          {
            "w": "It",
            "s": 20240,
            "e": 20340,
            "p": 0.99
          },
          {
            "w": "has",
            "s": 20340,
            "e": 20480,
            "p": 1.0
          },
          {
            "w": "been",
            "s": 20480,
            "e": 20640,
            "p": 1.0
          },
          {
            "w": "dripping",
            "s": 20640,
            "e": 20880,
            "p": 0.99
          },
          {
            "w": "since",
            "s": 20880,
            "e": 21240,
            "p": 1.0
          },
          {
            "w": "last",
            "s": 21240,
            "e": 21560,
            "p": 1.0
          },
          {
            "w": "week.",
            "s": 21560,
            "e": 21900,
            "p": 1.0
          }
        ],
        "heard": null
      },
      {
        "start_ms": 22440,
        "end_ms": 25820,
        "said_at": "2026-12-24T15:04:27Z",
        "said_until": "2026-12-24T15:04:30Z",
        "speaker": 2,
        "text": "Good idea. I will write both of them down so that I do not forget.",
        "words": [
          {
            "w": "Good",
            "s": 22440,
            "e": 22700,
            "p": 1.0
          },
          {
            "w": "idea.",
            "s": 22700,
            "e": 23040,
            "p": 0.99
          },
          {
            "w": "I",
            "s": 23480,
            "e": 23560,
            "p": 1.0
          },
          {
            "w": "will",
            "s": 23560,
            "e": 23700,
            "p": 1.0
          },
          {
            "w": "write",
            "s": 23700,
            "e": 23900,
            "p": 0.98
          },
          {
            "w": "both",
            "s": 23900,
            "e": 24160,
            "p": 1.0
          },
          {
            "w": "of",
            "s": 24160,
            "e": 24280,
            "p": 1.0
          },
          {
            "w": "them",
            "s": 24280,
            "e": 24440,
            "p": 1.0
          },
          {
            "w": "down",
            "s": 24440,
            "e": 24700,
            "p": 1.0
          },
          {
            "w": "so",
            "s": 24700,
            "e": 24920,
            "p": 0.97
          },
          {
            "w": "that",
            "s": 24920,
            "e": 25080,
            "p": 0.99
          },
          {
            "w": "I",
            "s": 25080,
            "e": 25180,
            "p": 1.0
          },
          {
            "w": "do",
            "s": 25180,
            "e": 25320,
            "p": 1.0
          },
          {
            "w": "not",
            "s": 25320,
            "e": 25480,
            "p": 1.0
          },
          {
            "w": "forget.",
            "s": 25480,
            "e": 25820,
            "p": 1.0
          }
        ],
        "heard": null
      }
    ],
    "speakers_status": "ready",
    "speakers": [
      {
        "number": 1,
        "person": null
      },
      {
        "number": 2,
        "person": {
          "id": "019b56b4-7c1e-7a50-9d3b-52f1c0a9e677",
          "name": "Anna"
        }
      }
    ],
    "lines_named": false
  },
  "summary": null,
  "corrections": {
    "written_title": null,
    "unplaced": []
  }
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 404

`not_found`. The server has no such thing, or nothing for it yet.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: not found</summary>

```json
{
  "error": {
    "code": "not_found",
    "message": "Not Found"
  }
}
```

</details>

#### Answer 413

`too_large`. Send fewer pages at a time.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: too large</summary>

```json
{
  "error": {
    "code": "too_large",
    "message": "Send at most 256 pages and 4 MiB at a time."
  }
}
```

</details>

#### Answer 422

`invalid_request`. The request does not have the described shape.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: invalid request</summary>

```json
{
  "error": {
    "code": "invalid_request",
    "message": "body.pages: Field required"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### GET /v1/people

Everyone who has been named, by name.

Needs a device token or a browser's session.

#### Answer 200

The people.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `self_id` | [Id](#id) or null | yes | The id of the person you marked as yourself, or null if nobody. |
| `people` | array of [Person](#person) | yes |  |

<details>
<summary>Example: people</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "self_id": "019b56b4-7c1e-7a50-9d3b-52f1c0a9e677",
  "people": [
    {
      "id": "019b56b4-7c1e-7a50-9d3b-52f1c0a9e677",
      "name": "Anna"
    },
    {
      "id": "019b56b4-91d2-7e08-8a6f-0b7f4c2d1e35",
      "name": "Ben"
    }
  ]
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### PUT /v1/people/self

Mark a named speaker as yourself.

Needs a device token or a browser's session.

Choose one named person from `/v1/people` for questions about your own words.
This replaces your previous choice on all your devices. A rename keeps the choice.
Removing that person or sending null clears it. Nothing about the recordings changes.

#### Request

Sent as `application/json`.

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `person_id` | string (uuid) or null | yes | The person's id from `/v1/people`, or null to clear your choice. |

<details>
<summary>Example: anna</summary>

```json
{
  "person_id": "019b56b4-7c1e-7a50-9d3b-52f1c0a9e677"
}
```

</details>

<details>
<summary>Example: clear</summary>

```json
{
  "person_id": null
}
```

</details>

#### Answer 204

The choice is saved. Read `self_id` in `/v1/people` to see it.

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 404

`not_found`. No named person on your list has that id. Your choice stays as it was.

Sent as `application/json`.

Body: [Error](#error).

#### Answer 413

`too_large`. The request is over 1 KiB.

Sent as `application/json`.

Body: [Error](#error).

#### Answer 422

`invalid_request`. Send `person_id` as a UUID or null.

Sent as `application/json`.

Body: [Error](#error).

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### PATCH /v1/people/{id}

Change someone's name in every recording.

Needs a device token or a browser's session.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `id` | path | [Id](#id) | yes |  |

#### Request

Sent as `application/json`.

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `name` | [PersonName](#personname) | yes |  |

<details>
<summary>Example: anna</summary>

```json
{
  "name": "Anna"
}
```

</details>

#### Answer 200

The person.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `person` | [Person](#person) | yes |  |

<details>
<summary>Example: renamed</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "person": {
    "id": "019b56b4-7c1e-7a50-9d3b-52f1c0a9e677",
    "name": "Anna"
  }
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 404

`not_found`. The server has no such thing, or nothing for it yet.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: not found</summary>

```json
{
  "error": {
    "code": "not_found",
    "message": "Not Found"
  }
}
```

</details>

#### Answer 409

`name_taken`. Someone else already has that name.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: name taken</summary>

```json
{
  "error": {
    "code": "name_taken",
    "message": "Someone else already has that name."
  }
}
```

</details>

#### Answer 413

`too_large`. Send fewer pages at a time.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: too large</summary>

```json
{
  "error": {
    "code": "too_large",
    "message": "Send at most 256 pages and 4 MiB at a time."
  }
}
```

</details>

#### Answer 422

`invalid_request`. The request does not have the described shape.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: invalid request</summary>

```json
{
  "error": {
    "code": "invalid_request",
    "message": "body.pages: Field required"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### DELETE /v1/people/{id}

Forget someone's name and voice.

Needs a device token or a browser's session.

Their recordings and words stay, labeled "Speaker 1" or whichever number they have.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `id` | path | [Id](#id) | yes |  |

#### Answer 204

The name and the voice are gone from the database.

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 404

`not_found`. The server has no such thing, or nothing for it yet.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: not found</summary>

```json
{
  "error": {
    "code": "not_found",
    "message": "Not Found"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### GET /v1/recordings/{id}/audio

A recording's audio, as Opus in an Ogg or MP4 file.

Needs a device token or a browser's session.

Both hold the same packets, so word times fit both. Safari plays the Ogg file but seeks
to the wrong place in it, up to minutes off in a long recording. The MP4 file is right in
every browser.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `id` | path | [Id](#id) | yes |  |
| `format` | query | one of `ogg`, `mp4` | no | `ogg` unless given. |
| `Range` | header | string | no | Such as `bytes=0-65535`. |

#### Answer 200

The whole file.

Sent as `audio/ogg`.

Sent as `audio/mp4`.

#### Answer 206

The range that was asked for.

Sent as `audio/ogg`.

Sent as `audio/mp4`.

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 404

`not_found`. The server has no such thing, or nothing for it yet.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: not found</summary>

```json
{
  "error": {
    "code": "not_found",
    "message": "Not Found"
  }
}
```

</details>

#### Answer 416

The range is outside the file.

#### Answer 422

`invalid_request`. The request does not have the described shape.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: invalid request</summary>

```json
{
  "error": {
    "code": "invalid_request",
    "message": "body.pages: Field required"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database, or the storage a recording's audio is in. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### GET /v1/export

Recordings in open formats, as a zip.

Needs a device token or a browser's session.

One recording, those of some days, or without parameters all of them. The zip has a folder
for each day, in the time zone set on the server. For each recording there is the audio as
recorded (`.opus`), the transcript as text once there is one (`.txt`), and a `.json` with
what [GET /v1/recordings/{id}/transcript](#get-v1recordingsidtranscript) answers, word
times included. The `.txt` header names the time zone for dated recordings, and its lines
show when the words were spoken, or their elapsed playback time if that is not known.
`SHA256SUMS` lists each file's SHA-256. If something had to be left out, such as audio
that is encrypted, `MISSING.txt` says what.

The zip is made while it is sent, so its size is not known before. If the server has to
stop on the way, the connection breaks off and what arrived does not open as a zip.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `recording` | query | [Id](#id) | no | Only this one. It cannot be asked for together with days. |
| `from` | query | string (date) | no | The first day, such as `2026-12-24`. Recordings without a date are left out. |
| `to` | query | string (date) | no | The last day. Recordings without a date are left out. |

#### Answer 200

The zip. `Content-Disposition` has a name to save it under.

Sent as `application/zip`.

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 404

`not_found`. The server has no such thing, or nothing for it yet.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: not found</summary>

```json
{
  "error": {
    "code": "not_found",
    "message": "Not Found"
  }
}
```

</details>

#### Answer 422

`invalid_request`. The request does not have the described shape.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: invalid request</summary>

```json
{
  "error": {
    "code": "invalid_request",
    "message": "body.pages: Field required"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### GET /v1/search

Find recordings by their words and by what they mean.

Needs a device token or a browser's session.

In `results`, recordings that contain every word of `q` come first, in any order and anywhere in them.
Capitals and punctuation make no difference. Only whole words match. Then come
recordings where something was said that means about the same as `q`.

When `combined` finds nothing and `q` has several words, `partial_results` has the
recordings that lack exactly one of them, such as a name the transcript spells another way.

A new recording is found by its words as soon as it has a transcript, and by its
meaning shortly after.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `q` | query | string | yes | At least 1 character, at most 500 characters. |
| `mode` | query | one of `combined`, `words`, `meaning` | no | `words` finds only recordings that contain every word. `meaning` goes by meaning alone. `combined` puts what both find in one list, `results`. Only when that is empty can it give `partial_results`, which each lack one word. `combined` unless given. |
| `limit` | query | integer | no | At least 1, at most 100, `50` unless given. |

#### Answer 200

The recordings that match, best first.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `query` | string | yes |  |
| `can_ask` | boolean | yes | Whether a language model is set up, so that `/v1/ask` can answer. |
| `untranscribed` | integer | yes | How many recordings with audio have no transcript, so nothing in them can be found. At least 0. |
| `results` | array of [SearchResult](#searchresult) | yes |  |
| `partial_results` | array of [PartialResult](#partialresult) | yes | Recordings with every word of `q` but one, best first. Empty unless `results` is. Say which word is missing wherever you show them. |

<details>
<summary>Example: dentist</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "query": "dentist",
  "can_ask": true,
  "untranscribed": 2,
  "results": [
    {
      "recording": {
        "id": "019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4",
        "pendant_id": "17293822569102707538",
        "storage_instance": "1733774400123",
        "first_page": 100,
        "last_page": 108,
        "started_at": "2026-12-24T15:04:05Z",
        "duration_ms": 11740,
        "has_encrypted_audio": false,
        "transcript_status": "ready",
        "has_words": true,
        "title": "Test recording and three reminders"
      },
      "snippet": "when no real device is connected, remember to buy coffee, call the dentist, and send",
      "matches": [
        {
          "start_ms": 8680,
          "end_ms": 8980,
          "said_at": "2026-12-24T15:04:13Z",
          "said_until": "2026-12-24T15:04:13Z",
          "text": "dentist,"
        }
      ]
    }
  ],
  "partial_results": []
}
```

</details>

<details>
<summary>Example: by meaning</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "query": "that talk about the teeth appointment",
  "can_ask": true,
  "untranscribed": 0,
  "results": [
    {
      "recording": {
        "id": "019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4",
        "pendant_id": "17293822569102707538",
        "storage_instance": "1733774400123",
        "first_page": 100,
        "last_page": 108,
        "started_at": "2026-12-24T15:04:05Z",
        "duration_ms": 11740,
        "has_encrypted_audio": false,
        "transcript_status": "ready",
        "has_words": true,
        "title": "Test recording and three reminders"
      },
      "snippet": "when no real device is connected, remember to buy coffee, call the dentist, and send",
      "matches": [
        {
          "start_ms": 4680,
          "end_ms": 9800,
          "said_at": "2026-12-24T15:04:09Z",
          "said_until": "2026-12-24T15:04:14Z",
          "text": "when no real device is connected, remember to buy coffee, call the dentist, and send"
        }
      ]
    }
  ],
  "partial_results": []
}
```

</details>

<details>
<summary>Example: partial</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "query": "Kaitlyn real",
  "can_ask": true,
  "untranscribed": 2,
  "results": [],
  "partial_results": [
    {
      "recording": {
        "id": "019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4",
        "pendant_id": "17293822569102707538",
        "storage_instance": "1733774400123",
        "first_page": 100,
        "last_page": 108,
        "started_at": "2026-12-24T15:04:05Z",
        "duration_ms": 11740,
        "has_encrypted_audio": false,
        "transcript_status": "ready",
        "has_words": true,
        "title": "Test recording and three reminders"
      },
      "snippet": "when no real device is connected, remember to buy coffee, call the dentist, and send",
      "matches": [
        {
          "start_ms": 5020,
          "end_ms": 5240,
          "said_at": "2026-12-24T15:04:10Z",
          "said_until": "2026-12-24T15:04:10Z",
          "text": "real"
        }
      ],
      "missing_word": "Kaitlyn"
    }
  ]
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 422

`invalid_request`. The request does not have the described shape.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: invalid request</summary>

```json
{
  "error": {
    "code": "invalid_request",
    "message": "body.pages: Field required"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### POST /v1/ask

Answer a question from what was said.

Needs a device token or a browser's session.

Finds what was said about the question by meaning and by words, and has the language model
the person chose answer from that alone. Each claim comes with the words it is based on.
A claim whose words nobody said is left out.

When the question asks what a named person said, or names a day, only that person's lines and
only those of that day are quoted. Days are in the server's time zone.

For "What did I say yesterday?", the model gets only yesterday's lines by the person
marked with `PUT /v1/people/self`. Without a choice the server searches everyone's lines
that day and says so in `notice`. Show it even when `claims` is empty.

`claims` is empty when nothing that was said answers the question.

The answer comes when the model is done, which can take minutes. The server gives the
model 4 minutes, so wait for 5. Nothing is kept, and asking again asks the model again.

#### Request

Sent as `application/json`.

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `question` | string | yes | At least 1 character, at most 500 characters. |

<details>
<summary>Example: dentist</summary>

```json
{
  "question": "What did I want to do about my teeth?"
}
```

</details>

#### Answer 200

The answer, or none.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `question` | string | yes |  |
| `notice` | string or null | yes | Why a search for your words included everyone's, or null otherwise. |
| `claims` | array of [Claim](#claim) | yes | The answer, a sentence at a time. Written by a model, so it can be wrong. |
| `provider` | one of `local`, `hosted` | yes |  |
| `model` | string | yes |  |

<details>
<summary>Example: answered</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "question": "What did I want to do about my teeth?",
  "notice": null,
  "claims": [
    {
      "text": "You wanted to call the dentist.",
      "citations": [
        {
          "recording": {
            "id": "019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4",
            "pendant_id": "17293822569102707538",
            "storage_instance": "1733774400123",
            "first_page": 100,
            "last_page": 108,
            "started_at": "2026-12-24T15:04:05Z",
            "duration_ms": 11740,
            "has_encrypted_audio": false,
            "transcript_status": "ready",
            "has_words": true,
            "title": "Test recording and three reminders"
          },
          "match": {
            "start_ms": 8280,
            "end_ms": 8980,
            "said_at": "2026-12-24T15:04:13Z",
            "said_until": "2026-12-24T15:04:13Z",
            "text": "when no real device is connected, remember to buy coffee, call the dentist, and send"
          }
        }
      ]
    }
  ],
  "provider": "local",
  "model": "gemma4"
}
```

</details>

<details>
<summary>Example: nothing found</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "question": "What did I say about scuba diving?",
  "notice": "You haven't marked a speaker as yourself, so I searched everyone's lines.",
  "claims": [],
  "provider": "local",
  "model": "gemma4"
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 413

`too_large`. Send fewer pages at a time.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: too large</summary>

```json
{
  "error": {
    "code": "too_large",
    "message": "Send at most 256 pages and 4 MiB at a time."
  }
}
```

</details>

#### Answer 422

`invalid_request`. The request does not have the described shape.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: invalid request</summary>

```json
{
  "error": {
    "code": "invalid_request",
    "message": "body.pages: Field required"
  }
}
```

</details>

#### Answer 424

The language model gave no answer. The message says why, for people.

- `no_model`: nobody has set one up.
- `model_away`: it is off or too busy. Asking again later can work.
- `model_failed`: its settings need a look, or it gave nothing that can be used.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: no model</summary>

```json
{
  "error": {
    "code": "no_model",
    "message": "The server has no language model to answer with. docs/summaries.md says how to set one up."
  }
}
```

</details>

<details>
<summary>Example: model away</summary>

```json
{
  "error": {
    "code": "model_away",
    "message": "The language model is off or too busy. Check that it is running, then ask again."
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### GET /v1/recaps

What happened on each day, newest first.

Needs a device token or a browser's session.

A day is listed once one of its recordings has a summary. A recording belongs to the day it
started, in the server's time zone. One without a time belongs to no day.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `before` | query | string (date) | no | `next_before` from the answer before this one. Leave it out for the newest. |
| `limit` | query | integer | no | At least 1, at most 100, `50` unless given. |

#### Answer 200

The days.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `time_zone` | string | yes | Such as `America/Chicago`. |
| `recaps` | array of [Recap](#recap) | yes |  |
| `next_before` | string (date) or null | yes | Pass it as `before` for older days. Null at the end. |

<details>
<summary>Example: recaps</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "time_zone": "America/Chicago",
  "recaps": [
    {
      "day": "2026-12-24",
      "status": "ready",
      "text": "You made one short test recording in the morning. Three things are left to do: buy coffee, call the dentist and send the project notes on Friday.",
      "error": null,
      "recordings": [
        {
          "id": "019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4",
          "pendant_id": "17293822569102707538",
          "storage_instance": "1733774400123",
          "first_page": 100,
          "last_page": 108,
          "started_at": "2026-12-24T15:04:05Z",
          "duration_ms": 11740,
          "has_encrypted_audio": false,
          "transcript_status": "ready",
          "has_words": true,
          "title": "Test recording and three reminders"
        }
      ],
      "action_items": [
        {
          "recording_id": "019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4",
          "text": "Buy coffee",
          "start_ms": 7320,
          "end_ms": 7960,
          "said_at": "2026-12-24T15:04:12Z",
          "said_until": "2026-12-24T15:04:12Z"
        },
        {
          "recording_id": "019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4",
          "text": "Call the dentist",
          "start_ms": 8280,
          "end_ms": 8980,
          "said_at": "2026-12-24T15:04:13Z",
          "said_until": "2026-12-24T15:04:13Z"
        },
        {
          "recording_id": "019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4",
          "text": "Send the project notes on Friday",
          "start_ms": 9600,
          "end_ms": 11240,
          "said_at": "2026-12-24T15:04:14Z",
          "said_until": "2026-12-24T15:04:16Z"
        }
      ]
    }
  ],
  "next_before": null
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 422

`invalid_request`. The request does not have the described shape.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: invalid request</summary>

```json
{
  "error": {
    "code": "invalid_request",
    "message": "body.pages: Field required"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### POST /mcp

How Claude and other tools search and read recordings.

Needs a tool token.

The [Model Context Protocol](https://modelcontextprotocol.io) over its Streamable HTTP
transport, in its 2026-07-28 version and the older ones that begin with `initialize`.
Each request is one JSON-RPC message, and nothing is kept between them.

The tools are `search_recordings`, `list_recordings`, `get_transcript` and `get_summary`.
They describe themselves in the answer to `tools/list`, and `docs/mcp.md` says how to let a
program use them. Search moments, transcript lines and action items include `clock_time`
in the server's `time_zone`, or null if the spoken time is unknown. `at` remains the
elapsed playback time. None of the tools changes anything.

#### Request

Sent as `application/json`.

Body: [RpcMessage](#rpcmessage).

<details>
<summary>Example: search</summary>

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "method": "tools/call",
  "params": {
    "name": "search_recordings",
    "arguments": {
      "query": "dentist"
    }
  }
}
```

</details>

#### Answer 200

The answer. When a tool cannot do what was asked, its `result` has `isError` and a
text that says why.

Sent as `application/json`.

Body: [RpcAnswer](#rpcanswer).

<details>
<summary>Example: dentist</summary>

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "result": {
    "content": [
      {
        "type": "text",
        "text": "{\"results\":[{\"recording\":{\"id\":\"019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4\",\"link\":\"https://recorder.example.com/recordings/019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4\",\"title\":\"Test recording and three reminders\",\"started_at\":\"2026-12-24T15:04:05Z\",\"duration_ms\":11740,\"transcript_status\":\"ready\"},\"moments\":[{\"text\":\"Remember to buy coffee, call the dentist, and send the project notes on Friday.\",\"at\":\"0:08\",\"clock_time\":\"9:04 AM\",\"start_ms\":8680,\"link\":\"https://recorder.example.com/recordings/019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4?t=8680\"}],\"more_moments\":false}],\"time_zone\":\"America/Chicago\"}"
      }
    ],
    "isError": false,
    "structuredContent": {
      "results": [
        {
          "recording": {
            "id": "019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4",
            "link": "https://recorder.example.com/recordings/019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4",
            "title": "Test recording and three reminders",
            "started_at": "2026-12-24T15:04:05Z",
            "duration_ms": 11740,
            "transcript_status": "ready"
          },
          "moments": [
            {
              "text": "Remember to buy coffee, call the dentist, and send the project notes on Friday.",
              "at": "0:08",
              "clock_time": "9:04 AM",
              "start_ms": 8680,
              "link": "https://recorder.example.com/recordings/019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4?t=8680"
            }
          ],
          "more_moments": false
        }
      ],
      "time_zone": "America/Chicago"
    }
  }
}
```

</details>

#### Answer 202

The message was one that asks for no answer.

#### Answer 400

The body is not a message of the protocol version the request names.

Sent as `application/json`.

Body: [RpcAnswer](#rpcanswer).

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked, or belongs to a device.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This token does not open the server's tools. Make one with: wordfob tokens create"
  }
}
```

</details>

#### Answer 403

The request has an `Origin`, so a web page sent it. No page may use the tools.

Sent as `text/plain`.

Body: string.

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### GET /v1/devices

The devices that are let in, the one used last first.

Needs a device token or a browser's session.

Phones and browsers that are paired. One that was revoked is left out, and so is a browser
that nobody has used for 90 days, which has to sign in again.

#### Answer 200

The devices.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `devices` | array of [PairedDevice](#paireddevice) | yes |  |

<details>
<summary>Example: devices</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "devices": [
    {
      "id": "019b5af0-52b7-7c61-8d0e-6f1a2b3c4d5e",
      "name": "Safari on Mac",
      "platform": "web",
      "paired_at": "2026-12-25T18:02:11Z",
      "last_seen_at": "2026-12-26T14:05:40Z"
    },
    {
      "id": "019b56a1-3c40-7e0b-9a55-0c8f3a0f7c11",
      "name": "iPhone",
      "platform": "ios",
      "paired_at": "2026-12-24T15:04:05Z",
      "last_seen_at": "2026-12-26T13:51:07Z"
    },
    {
      "id": "019b57c2-0a11-7d3f-b7a4-9e8d7c6b5a43",
      "name": "Kitchen iPad",
      "platform": "ios",
      "paired_at": "2026-12-24T20:18:43Z",
      "last_seen_at": null
    }
  ]
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### DELETE /v1/devices/{id}

Refuse a device from its next request on.

Needs a device token or a browser's session.

What it backed up stays. A pairing code that nobody has used ends too, because whoever has
the device may have seen it. Noted in `/v1/changes`.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `id` | path | [Id](#id) | yes | An `id` from the list. Anything that no list could hold is refused with 422. |

#### Answer 204

The device is refused from now on.

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 404

`not_found`. The server has no such thing, or nothing for it yet.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: not found</summary>

```json
{
  "error": {
    "code": "not_found",
    "message": "Not Found"
  }
}
```

</details>

#### Answer 422

`invalid_request`. The request does not have the described shape.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: invalid request</summary>

```json
{
  "error": {
    "code": "invalid_request",
    "message": "body.pages: Field required"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### GET /v1/tool-tokens

The tools that are let in, the one used last first.

Needs a device token or a browser's session.

Tools such as Claude that have a token for `/mcp`, by the name each token was made with. One
that was revoked is left out. The tokens themselves are never given out.

#### Answer 200

The tools' tokens.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `tool_tokens` | array of [ToolToken](#tooltoken) | yes |  |

<details>
<summary>Example: tool tokens</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "tool_tokens": [
    {
      "id": "019b5a31-6c08-7b94-a1d2-7a8b9c0d1e2f",
      "name": "Claude on my laptop",
      "made_at": "2026-12-25T14:33:10Z",
      "last_used_at": "2026-12-26T13:47:22Z"
    },
    {
      "id": "019b5a35-01fe-7d27-b6c3-8b9c0d1e2f30",
      "name": "Notes script",
      "made_at": "2026-12-25T14:37:11Z",
      "last_used_at": null
    }
  ]
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### DELETE /v1/tool-tokens/{id}

Refuse a tool from its next request on.

Needs a device token or a browser's session.

What it has already read stays in its conversations. Noted in `/v1/changes`.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `id` | path | [Id](#id) | yes | An `id` from the list. Anything that no list could hold is refused with 422. |

#### Answer 204

The tool is refused from now on.

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 404

`not_found`. The server has no such thing, or nothing for it yet.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: not found</summary>

```json
{
  "error": {
    "code": "not_found",
    "message": "Not Found"
  }
}
```

</details>

#### Answer 422

`invalid_request`. The request does not have the described shape.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: invalid request</summary>

```json
{
  "error": {
    "code": "invalid_request",
    "message": "body.pages: Field required"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### POST /v1/pairing-codes

Make a code that pairs one more device.

Needs a device token or a browser's session.

The code works once, for 10 minutes, and ends the owner's last one. It is in this answer and
nowhere else, because the server keeps only its hash. Noted in `/v1/changes`, without the code.

#### Answer 201

The code, and the link and QR code that hold it.

Sent as `application/json`.

Body: [PairingCode](#pairingcode).

<details>
<summary>Example: made</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "id": "019b5af4-90d6-7b0a-8c31-5e2f7a9d1b64",
  "code": "Zk3nT8wQ1yXb5uLrVh2sPA",
  "address": "https://recorder.example.com",
  "link": "https://recorder.example.com/pair?code=Zk3nT8wQ1yXb5uLrVh2sPA",
  "qr": [
    "00000000000000000000000000000000000000000",
    "00000000000000000000000000000000000000000",
    "00000000000000000000000000000000000000000",
    "00000000000000000000000000000000000000000",
    "00001111111010110010100110010011111110000",
    "00001000001011101010111000010010000010000",
    "00001011101001000111001110110010111010000",
    "00001011101010010000000110100010111010000",
    "00001011101000111010110100100010111010000",
    "00001000001001011100100110000010000010000",
    "00001111111010101010101010101011111110000",
    "00000000000010000010010000011000000000000",
    "00001011011101100010111101001010010110000",
    "00001010000010101000011111010011011110000",
    "00001100111010110010111001111101110010000",
    "00000000110111100100000100011001010110000",
    "00001111101101010000110011110100110000000",
    "00001101100111011010101110111110001100000",
    "00000101111110001100001100000011111000000",
    "00000101010011001000001101110110011000000",
    "00000110101111000110001011100110111000000",
    "00000011110010100101000010011010110010000",
    "00001010001101001111111001000011101100000",
    "00000001010011110101110010100000100110000",
    "00000111011111100011001001100000011110000",
    "00001101010100010000100111110010001010000",
    "00000010001001101000011011011010001110000",
    "00000100100111101011101100110111110000000",
    "00001001101101100011011110001111100110000",
    "00000000000010101111110100011000110000000",
    "00001111111011101110011110111010100000000",
    "00001000001010110100001011111000111100000",
    "00001011101000110110101001111111101010000",
    "00001011101011101101110111010001011010000",
    "00001011101011000001010010111011010000000",
    "00001000001001110000010010001001100010000",
    "00001111111010100111111001000010101000000",
    "00000000000000000000000000000000000000000",
    "00000000000000000000000000000000000000000",
    "00000000000000000000000000000000000000000",
    "00000000000000000000000000000000000000000"
  ],
  "expires_in_seconds": 600
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 409

`no_address`. The request came to an address that only works on the server's own computer,
and `WORDFOB_PUBLIC_URL` does not name another one.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: no address</summary>

```json
{
  "error": {
    "code": "no_address",
    "message": "The server does not know the address other devices reach it at. Set WORDFOB_PUBLIC_URL in its .env, such as https://recorder.example.com"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### GET /v1/pairing-codes/{id}

Which device has used a code.

Needs a device token or a browser's session.

For a page that shows a code. Any of the owner's devices can ask, and the code itself is not
in the answer.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `id` | path | [Id](#id) | yes | The `id` in the answer to `POST /v1/pairing-codes`. It is not the code, and no list has it. |

#### Answer 200

The code still works, or a device has used it.

Sent as `application/json`.

Body: [PairingCodeUse](#pairingcodeuse).

<details>
<summary>Example: used</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "id": "019b5af4-90d6-7b0a-8c31-5e2f7a9d1b64",
  "device": {
    "id": "019b57c2-0a11-7d3f-b7a4-9e8d7c6b5a43",
    "name": "Kitchen iPad"
  }
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 404

`not_found`. The code has ended: its 10 minutes are over, the owner has a newer one, a device
was revoked, the device that made it signed out, or there were 10 wrong tries.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: not found</summary>

```json
{
  "error": {
    "code": "not_found",
    "message": "Not Found"
  }
}
```

</details>

#### Answer 422

`invalid_request`. The request does not have the described shape.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: invalid request</summary>

```json
{
  "error": {
    "code": "invalid_request",
    "message": "body.pages: Field required"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### GET /v1/storage

How much room the recordings take on the server.

Needs a device token or a browser's session.

#### Answer 200

The sizes, as they are now.

Sent as `application/json`.

Body: [Storage](#storage).

<details>
<summary>Example: storage</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "page_bytes": 68419584,
  "audio_bytes": 41870336,
  "database_bytes": 151650304
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### GET /v1/jobs

The work that waits, runs or has failed.

Needs a device token or a browser's session.

A failed job is left out once a newer one does the same work, and once the recording it was
for is gone.

#### Answer 200

The jobs.

Sent as `application/json`.

Body: [Jobs](#jobs).

<details>
<summary>Example: jobs</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "waiting": [
    {
      "kind": "summarize",
      "waiting": 2,
      "running": 0
    },
    {
      "kind": "transcribe",
      "waiting": 3,
      "running": 1
    }
  ],
  "failed": [
    {
      "id": "019b5b02-1f6a-7b90-a1c4-2d3e4f506172",
      "kind": "transcribe",
      "failed_at": "2026-12-26T13:22:09Z",
      "error": "RuntimeError: The recording's pages do not match it",
      "day": null,
      "recording": {
        "id": "019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4",
        "first_page": 100,
        "started_at": "2026-12-24T15:04:05Z"
      }
    },
    {
      "id": "019b5a77-6c0d-7e21-92b8-8a7b6c5d4e3f",
      "kind": "recap",
      "failed_at": "2026-12-26T09:00:31Z",
      "error": "ModelError: The model's answer is not a recap",
      "day": "2026-12-25",
      "recording": null
    }
  ],
  "failed_count": 2
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### POST /v1/jobs/{id}/retry

Queue one failed job again.

Needs a device token or a browser's session.

It gets all of its tries once more. Noted in `/v1/changes`.

#### Parameters

| Name | In | Type | Required | Meaning |
| --- | --- | --- | --- | --- |
| `id` | path | [Id](#id) | yes | An `id` from the list. Anything that no list could hold is refused with 422. |

#### Answer 204

The job waits for the worker.

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 404

`not_found`. The server has no such thing, or nothing for it yet.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: not found</summary>

```json
{
  "error": {
    "code": "not_found",
    "message": "Not Found"
  }
}
```

</details>

#### Answer 409

`not_failed`. The job was queued again already, or a newer one does its work.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: not failed</summary>

```json
{
  "error": {
    "code": "not_failed",
    "message": "This job is not failed any more, or a newer one does its work."
  }
}
```

</details>

#### Answer 422

`invalid_request`. The request does not have the described shape.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: invalid request</summary>

```json
{
  "error": {
    "code": "invalid_request",
    "message": "body.pages: Field required"
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### GET /v1/backups

How the server's backups are doing.

Needs a device token or a browser's session.

#### Answer 200

The last backup, the last one that is proven to restore, and what is coming.

Sent as `application/json`.

Body: [Backups](#backups).

<details>
<summary>Example: backups</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "state": "ok",
  "asked_at": null,
  "running_since": null,
  "last": {
    "started_at": "2026-12-26T09:00:00Z",
    "finished_at": "2026-12-26T09:00:14Z",
    "restores": true,
    "error": null
  },
  "last_passed": {
    "started_at": "2026-12-26T09:00:00Z",
    "checked_at": "2026-12-26T09:01:43Z"
  },
  "every_hours": 24,
  "keep": 7
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`not_server_owner`. A backup holds what everyone on the server has, so only the owner that
the server made on its first start can see and make them. Or `other_site`, as elsewhere.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: not server owner</summary>

```json
{
  "error": {
    "code": "not_server_owner",
    "message": "Only the server's own owner can see and make backups."
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### POST /v1/backups

Ask for a backup now.

Needs a device token or a browser's session.

The backup service begins within seconds. While one was asked for or runs, asking again
changes nothing, so that no second one takes the place of an older backup. Noted in
`/v1/changes`. Restoring a backup is a command on the server and has no route.

#### Answer 202

The backup was asked for, or one runs already.

Sent as `application/json`.

Body: [Backups](#backups).

<details>
<summary>Example: asked</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "state": "ok",
  "asked_at": "2026-12-26T14:06:02Z",
  "running_since": null,
  "last": {
    "started_at": "2026-12-26T09:00:00Z",
    "finished_at": "2026-12-26T09:00:14Z",
    "restores": true,
    "error": null
  },
  "last_passed": {
    "started_at": "2026-12-26T09:00:00Z",
    "checked_at": "2026-12-26T09:01:43Z"
  },
  "every_hours": 24,
  "keep": 7
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`not_server_owner`. A backup holds what everyone on the server has, so only the owner that
the server made on its first start can see and make them. Or `other_site`, as elsewhere.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: not server owner</summary>

```json
{
  "error": {
    "code": "not_server_owner",
    "message": "Only the server's own owner can see and make backups."
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

### GET /v1/changes

What was changed about the server, from which device and when.

Needs a device token or a browser's session.

The newest 50 changes made through the API: a pairing code made, a device or a tool
revoked, a job retried or a backup asked for. What was refused is not in it.

#### Answer 200

The changes, newest first.

Sent as `application/json`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `changes` | array of [Change](#change) | yes |  |

<details>
<summary>Example: changes</summary>

```json
{
  "restore_id": "9e6f4a5c-6a9b-4d67-8f43-1f2f0a7d5b10",
  "changes": [
    {
      "id": "019b5b2a-0c4e-7f13-8b2d-1a2b3c4d5e6f",
      "changed_at": "2026-12-26T14:06:02Z",
      "device_id": "019b5af0-52b7-7c61-8d0e-6f1a2b3c4d5e",
      "device_name": "Safari on Mac",
      "action": "backup_asked",
      "subject": null
    },
    {
      "id": "019b5b29-4b17-7e62-8f0a-5e6f708192a3",
      "changed_at": "2026-12-26T14:05:11Z",
      "device_id": "019b5af0-52b7-7c61-8d0e-6f1a2b3c4d5e",
      "device_name": "Safari on Mac",
      "action": "tool_revoked",
      "subject": "Claude on my old laptop"
    },
    {
      "id": "019b5b28-7d90-7a45-9c3e-2b3c4d5e6f70",
      "changed_at": "2026-12-26T14:04:19Z",
      "device_id": "019b5af0-52b7-7c61-8d0e-6f1a2b3c4d5e",
      "device_name": "Safari on Mac",
      "action": "device_revoked",
      "subject": "Old iPhone"
    },
    {
      "id": "019b5b27-3e51-7c68-a04f-3c4d5e6f7081",
      "changed_at": "2026-12-26T14:02:55Z",
      "device_id": "019b5af0-52b7-7c61-8d0e-6f1a2b3c4d5e",
      "device_name": "Safari on Mac",
      "action": "job_retried",
      "subject": "transcribe"
    },
    {
      "id": "019b5b26-12af-7d8b-b150-4d5e6f708192",
      "changed_at": "2026-12-26T14:01:37Z",
      "device_id": "019b5af0-52b7-7c61-8d0e-6f1a2b3c4d5e",
      "device_name": "Safari on Mac",
      "action": "code_made",
      "subject": null
    }
  ]
}
```

</details>

#### Answer 401

`token_invalid`. The token is missing, unknown or revoked. Pair again.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: token invalid</summary>

```json
{
  "error": {
    "code": "token_invalid",
    "message": "This device is not paired with the server."
  }
}
```

</details>

#### Answer 403

`other_site`. A browser says that another page made this request, or does not say that the
server's own page did. Never for a request with a token.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: other site</summary>

```json
{
  "error": {
    "code": "other_site",
    "message": "Only the server's own pages can do this."
  }
}
```

</details>

#### Answer 503

`unavailable`. The server cannot reach its database. Try again shortly.

Sent as `application/json`.

Body: [Error](#error).

<details>
<summary>Example: unavailable</summary>

```json
{
  "error": {
    "code": "unavailable",
    "message": "The server cannot reach its database. Try again shortly."
  }
}
```

</details>

## Schemas

### RpcMessage

One message of JSON-RPC 2.0. The protocol's specification says what each holds.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `jsonrpc` | one of `2.0` | yes |  |
| `id` | string or integer | no | Left out when no answer is wanted. |
| `method` | string | yes | Such as `tools/list` or `tools/call`. |
| `params` | object | no |  |

### RpcAnswer

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `jsonrpc` | one of `2.0` | yes |  |
| `id` | string or integer or null | yes |  |
| `result` | object | no |  |
| `error` | object | no |  |
| `error.code` | integer | yes |  |
| `error.message` | string | yes |  |

### Id

String, at least 1 character.

### UInt64

A 64-bit number in decimal, at most 18446744073709551615.

String, matches `^(0|[1-9][0-9]{0,19})$`.

### Sha256

String, matches `^[0-9a-f]{64}$`.

### Time

String (date-time), matches `^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$`.

### Error

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `error` | object | yes |  |
| `error.code` | string | yes | For programs. It does not change. |
| `error.message` | string | yes | For people. It may change. |

### Health

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `status` | one of `ok`, `upgrading`, `unavailable` | yes | `upgrading` while a new version of the server changes the database for its use. |
| `version` | string | yes |  |
| `server_id` | [Id](#id) or null | yes | Null unless `database` is `ok`. |
| `restore_id` | [Id](#id) or null | yes | Null unless `database` is `ok`. |
| `database` | one of `ok`, `upgrading`, `not_upgraded`, `unreachable` | yes | - `ok`: it can be used.<br>- `upgrading`: it is being backed up and upgraded for this version of the server.<br>- `not_upgraded`: an older version ran it last, and no upgrade is running. It has not begun yet, or it failed and changed nothing. The backup service's log says why.<br>- `unreachable`: it does not answer. |
| `backups` | one of `none`, `ok`, `failed`, `late`, `null` | yes | How the server's own backups are doing. Null unless `database` is `ok`.<br>- `none`: no backup has finished yet.<br>- `ok`: the newest backup was written and proven to restore.<br>- `failed`: the newest backup could not be written, or failed its restore check.<br>- `late`: the next backup is long overdue, or the clock moved back and a new backup is due. |
| `last_backup_at` | [Time](#time) or null | yes | When the last good backup finished. Null before the first. |
| `last_restore_check_at` | [Time](#time) or null | yes | When a backup was last proven to restore. Null before the first. |

### Device

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `id` | [Id](#id) | yes |  |
| `name` | string | yes |  |

### Owner

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `id` | [Id](#id) | yes |  |
| `name` | string | yes |  |

### Server

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `id` | [Id](#id) | yes |  |
| `name` | string | yes |  |
| `restore_id` | [Id](#id) | yes |  |
| `version` | string | yes |  |

### LanguageModel

Who is sent the words of every transcript, and of each question with the lines that may
answer it. The key is never part of it.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `provider` | one of `none`, `local`, `hosted` | yes | `local` is a model at a private address, and `hosted` a company's. `none` also stands for settings that cannot work, because nothing is sent then. |
| `host` | string | no | The host name in the server's settings, such as `api.openai.com`. Only with `hosted`, and always then. At least 1 character. |

### Tools

The tools, such as Claude, that have a token for `/mcp` now. Each can read every transcript,
the names of speakers and the summaries.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `[].name` | string | yes | The name the owner gave it. At least 1 character, at most 200 characters. |

### Me

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `device` | [Device](#device) | yes |  |
| `owner` | [Owner](#owner) | yes |  |
| `server` | [Server](#server) | yes |  |
| `language_model` | [LanguageModel](#languagemodel) | yes |  |
| `tools` | [Tools](#tools) | yes |  |

### PageKey

One stored copy of a page. The hash is part of the key because a pendant can send an
unfinished copy of a page before the finished one, and the server keeps both.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `pendant_id` | [UInt64](#uint64) | yes |  |
| `storage_instance` | [UInt64](#uint64) | yes |  |
| `page_index` | integer (int64) | yes | At least 0. |
| `sha256` | [Sha256](#sha256) | yes |  |

### PageUpload

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `pendant_id` | [UInt64](#uint64) | yes |  |
| `storage_instance` | [UInt64](#uint64) | yes |  |
| `page_index` | integer (int64) | yes | At least 0. |
| `sha256` | [Sha256](#sha256) | yes |  |
| `body` | string | yes | The page exactly as the pendant sent it, in padded base64. It may be empty. Base64 text. |
| `session` | integer (int64) | yes |  |
| `run` | integer (int64) | yes |  |

### Deletion

What was deleted, by its pages. It holds no title and no words. New kinds may be added to
`scope` and `reason`.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `id` | [Id](#id) | yes |  |
| `pendant_id` | [UInt64](#uint64) | yes |  |
| `storage_instance` | [UInt64](#uint64) | yes |  |
| `first_page` | integer (int64) | yes | At least 0. |
| `last_page` | integer (int64) | yes | At least 0. |
| `scope` | one of `all` | yes | `all`: the pages and everything made from them. |
| `reason` | one of `person` | yes | `person`: someone asked for it. |
| `status` | one of `waiting`, `erasing`, `erased`, `undone` | yes | - `waiting`: hidden, and it can be undone until `erase_after`.<br>- `erasing`: it can no longer be undone, and the server is not done erasing it.<br>- `erased`: the server has looked, and nothing of it is left in its database or its audio.<br>- `undone`: the recording is back. |
| `asked_at` | [Time](#time) | yes |  |
| `asked_by` | [Id](#id) or null | yes | The id of the device it was deleted on, if the server still knows it. |
| `erase_after` | [Time](#time) | yes |  |
| `seconds_to_undo` | integer or null | yes | How much of the time to undo it is left, by the server's clock. A device whose clock differs counts these seconds and doesn't compare `erase_after` with its own time. Null unless the status is `waiting`. |
| `erased_at` | [Time](#time) or null | yes | When nothing of its pages was left on the server. That is before `asked_at` when the same recording had been deleted and erased before. |
| `undone_at` | [Time](#time) or null | yes |  |
| `in_backups_until` | [Time](#time) or null | yes | When the last of the server's own backups that holds the recording is replaced by a newer one, if they go as they should. While they fail it moves on. Null once none is left, and for a deletion that was undone. Copies of backups kept elsewhere are not counted. |

### Recording

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `id` | [Id](#id) | yes |  |
| `pendant_id` | [UInt64](#uint64) | yes |  |
| `storage_instance` | [UInt64](#uint64) | yes |  |
| `first_page` | integer | yes | At least 0. |
| `last_page` | integer | yes | At least 0. |
| `started_at` | [Time](#time) or null | yes | When its first sound was recorded. Null when the pendant did not know the time. |
| `duration_ms` | integer | yes | At least 0. |
| `has_encrypted_audio` | boolean | yes | Some of it was encrypted for another app and cannot be played or transcribed. |
| `transcript_status` | one of `none`, `queued`, `running`, `ready`, `failed` | yes | `none` when all of it is encrypted. It then has no audio or transcript either. |
| `has_words` | boolean or null | yes | Whether any words were heard in it. Null until its transcript is ready, and while there are none yet but a new transcript is to be made, as when the recording has grown. The apps leave recordings without words out of their list, until somebody asks for them. |
| `title` | string or null | yes | What it is about, in a few words: the owner's title, or else the model's. Null until its first summary is ready. |

### ListedRecording

A recording in the list, with who speaks in it.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `id` | [Id](#id) | yes |  |
| `pendant_id` | [UInt64](#uint64) | yes |  |
| `storage_instance` | [UInt64](#uint64) | yes |  |
| `first_page` | integer | yes | At least 0. |
| `last_page` | integer | yes | At least 0. |
| `started_at` | [Time](#time) or null | yes | When its first sound was recorded. Null when the pendant did not know the time. |
| `duration_ms` | integer | yes | At least 0. |
| `has_encrypted_audio` | boolean | yes | Some of it was encrypted for another app and cannot be played or transcribed. |
| `transcript_status` | one of `none`, `queued`, `running`, `ready`, `failed` | yes | `none` when all of it is encrypted. It then has no audio or transcript either. |
| `has_words` | boolean or null | yes | Whether any words were heard in it. Null until its transcript is ready, and while there are none yet but a new transcript is to be made, as when the recording has grown. The apps leave recordings without words out of their list, until somebody asks for them. |
| `title` | string or null | yes | What it is about, in a few words: the owner's title, or else the model's. Null until its first summary is ready. |
| `people` | array of string | yes | The names the owner gave to the people who speak in it, the one with the most words first. Leaves out the person the owner marked as themselves, and voices without a name. Empty when nobody is left, and until its speakers are known. Older servers do not send it. |

### SaidAt

When it was said, by the pendant's clock. This is not `started_at` plus `start_ms`: the pendant
skips the pauses and the audio leaves them out. Null when `started_at` is, and right after an
update of the server, until it has read the times of the recordings it already had.

[Time](#time) or null.

### SaidUntil

When the last of it was said, by the pendant's clock. It can be minutes after `said_at` when
there is a pause in between. Null when `said_at` is.

[Time](#time) or null.

### ActionItem

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `text` | string | yes | What to do. |
| `start_ms` | integer | yes | Where it was said, as in a word's `s`. At least 0. |
| `end_ms` | integer | yes | At least 0. |
| `said_at` | [SaidAt](#saidat) | yes |  |
| `said_until` | [SaidUntil](#saiduntil) | yes |  |

### Chapter

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `title` | string | yes | What it is about, in a few words. |
| `start_ms` | integer | yes | Where it starts, as in a word's `s`. It lasts until the next one. At least 0. |
| `said_at` | [SaidAt](#saidat) | yes |  |

### Summary

Written by the model the server's owner chose. It can be wrong.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `status` | one of `queued`, `running`, `ready`, `failed` | yes |  |
| `title` | string or null | yes | As in the recording. Null until ready, and when nothing was said. After the transcript changed, the title and summary from before stay until the new ones are ready. While a recording grows they are written again every 15 minutes at most, and `status` stays `ready` in between. Without a model it stays `ready` too, and they are written again once one is on. When only a word or two was heard, no model is asked: `title` and `summary` say that too little was said, and `provider` and `model` are null. |
| `summary` | string or null | yes |  |
| `action_items` | array of [ActionItem](#actionitem) | yes | In the order they were said. |
| `chapters` | array of [Chapter](#chapter) | yes | Where the talk turns to something else, in order and 12 at most. Empty for a recording under about 15 minutes, for one that stays with one thing, and until a long recording summarized by an older version of the server has got its chapters. |
| `provider` | one of `local`, `hosted`, `null` | yes | `local`: the model ran on the owner's own computer or network. `hosted`: the transcript was sent to a company the owner chose. |
| `model` | string or null | yes |  |
| `error` | string or null | yes | Why the last try did not work, for people. While `status` is `queued` it is tried again by itself. |

### Recap

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `day` | string (date) | yes |  |
| `status` | one of `queued`, `ready`, `failed` | yes | `queued` when the day's recordings have changed since the text was written. The older text is still given. |
| `text` | string or null | yes |  |
| `error` | string or null | yes | Why it failed, for people. |
| `recordings` | array of [Recording](#recording) | yes | The day's recordings that have a summary, earliest first. |
| `action_items` | array of object | yes | Those of the day's recordings, in the order they were said. |
| `action_items[].text` | string | yes | What to do. |
| `action_items[].start_ms` | integer | yes | Where it was said, as in a word's `s`. At least 0. |
| `action_items[].end_ms` | integer | yes | At least 0. |
| `action_items[].said_at` | [SaidAt](#saidat) | yes |  |
| `action_items[].said_until` | [SaidUntil](#saiduntil) | yes |  |
| `action_items[].recording_id` | [Id](#id) | yes |  |

### Transcript

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `status` | one of `queued`, `running`, `ready`, `failed` | yes |  |
| `language` | string or null | yes | Such as `en`: the language the engine heard, or the one the server's settings name for it. Null until ready, when nobody spoke, and from an engine that was told none and does not say which one it heard. |
| `engine` | string or null | yes |  |
| `model` | string or null | yes |  |
| `text` | string | yes |  |
| `error` | string or null | yes | Why it failed, for people. Null unless `status` or `again` is `failed`. |
| `again` | one of `queued`, `running`, `failed`, `null` | yes | How far the next transcript is, when there is to be one: the recording has grown, or somebody asked for its transcript once more. Null when this is the newest.<br>- `queued` or `running`: a new one is on its way, and this one stays until then. If the recording has grown, this one ends before it does.<br>- `failed`: this one stays, and `error` says why there is no new one. |
| `segments` | array of [Segment](#segment) | yes | In the order they begin. From dots.scribe-mini they can overlap, where people talk at once. |
| `speakers_status` | one of `none`, `queued`, `ready`, `failed` | yes | - `none`: the words are not ready, so nobody has looked for speakers.<br>- `queued`: the words are ready and the speakers follow. Words that had speakers before keep them until then.<br>- `ready`: every segment has its speaker, as far as the server can tell.<br>- `failed`: the server tried and gave up. The words are unaffected. |
| `speakers` | array of [Speaker](#speaker) | yes | In the order they first speak. Empty until the first labels are ready. When the owner has put single lines right, a number can be missing. |
| `lines_named` | boolean | yes | Whether the owner has said of single lines who said them. When they took every name off, `speakers` is empty and this is still true. |

### Vocabulary

Most important first. The server drops spaces around a word and words that are there twice.
Whisper reads about 220 tokens of it, which is 40 names of one word. A name that sounds like
an everyday word can appear in its place.

Array of string, at most 40 items.

### Speaker

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `number` | integer | yes | Counts within this recording. Show "Speaker 1" while there is no person. At least 1. |
| `person` | [Person](#person) or null | yes | Null until somebody names this voice. Two speakers can be the same person. |

### Person

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `id` | [Id](#id) | yes |  |
| `name` | [PersonName](#personname) | yes |  |

### PersonName

On one line. Spaces around it are dropped.

String, at least 1 character, at most 100 characters.

### Segment

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `speaker` | integer or null | yes | A `number` in `speakers`. Null before they are ready, when too little was heard to tell, or when the owner took the name off this line. At least 1. |
| `start_ms` | integer | yes | At least 0. |
| `end_ms` | integer | yes | At least 0. |
| `said_at` | [SaidAt](#saidat) | yes |  |
| `said_until` | [SaidUntil](#saiduntil) | yes |  |
| `text` | string | yes |  |
| `words` | array of [Word](#word) | yes |  |
| `heard` | string or null | yes | What the engine heard, if the owner corrected the line. `text` and `words` are then the owner's. |

### Word

Times are milliseconds into the recording's audio: its Opus packets in page order,
20 ms each. The phone builds the same audio from its own pages, so they fit there too.

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `w` | string | yes | The word. |
| `s` | integer | yes | Where it starts. At least 0. |
| `e` | integer | yes | Where it ends. At least 0. |
| `p` | number | yes | How sure the engine is. 1 for the owner's words, and always 1 from Cohere Transcribe and dots.scribe-mini, which do not say. At least 0, at most 1. |

### SeenLine

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `start_ms` | integer | yes | The segment's `start_ms`. At least 0. |
| `number` | integer | yes | Which it is of the segments that begin then, from 1. At least 1. |
| `count` | integer | yes | How many segments begin then. At least 1. |
| `text` | string | yes | The segment's `text`. |

### CorrectedLine

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `start_ms` | integer | yes | The segment's `start_ms`. At least 0. |
| `number` | integer | yes | Which it is of the segments that begin then, from 1. When two people talk at once, two segments can begin together and say the same. At least 1. |
| `count` | integer | yes | How many segments begin then. If there are more or fewer since, nothing is corrected: `number` can be another segment by now. At least 1. |
| `was` | string | yes | The segment's `text` until now. If it has changed since, nothing is corrected. |
| `text` | string | yes | What was said. At least 1 character, at most 10000 characters. |

### Corrections

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `written_title` | string or null | yes | The title the model wrote, if the owner corrected it. Null while it has the model's. |
| `unplaced` | array of [UnplacedCorrection](#unplacedcorrection) | yes | What the owner corrected in an earlier transcript and no longer fits this one, earliest first. Each stays until the moment is found again, the owner writes those words there themselves, or it is removed. |

### UnplacedCorrection

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `id` | [Id](#id) | yes |  |
| `kind` | one of `words`, `title` | yes | - `words`: other words are heard at that moment now.<br>- `title`: the title of a recording that has become part of this one. |
| `start_ms` | integer | yes | Where the moment is in the recording now. At least 0. |
| `end_ms` | integer | yes | At least 0. |
| `said_at` | [SaidAt](#saidat) | yes |  |
| `said_until` | [SaidUntil](#saiduntil) | yes |  |
| `heard` | string | yes | What was heard then. For a title, what the model wrote. |
| `corrected` | string | yes | What the owner made of it. |
| `heard_before` | string | yes | The word heard before it then. Empty at the start of a recording, and for a title. |
| `heard_after` | string | yes | The word heard after it then. |

### SearchResult

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `recording` | [Recording](#recording) | yes |  |
| `snippet` | string | yes | Plain text around the first match. |
| `matches` | array of [Match](#match) | yes | The best place comes first: open the recording there. Then every other word of `q` that was said in it, earliest first. At most 100 in all. A place found by its meaning is a whole segment of the transcript. |

### PartialResult

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `recording` | [Recording](#recording) | yes |  |
| `snippet` | string | yes | Plain text around the first match. |
| `matches` | array of [Match](#match) | yes | The best place comes first: open the recording there. Then every other word of `q` that was said in it, earliest first. At most 100 in all. A place found by its meaning is a whole segment of the transcript. |
| `missing_word` | string | yes | The word of `q` that is not in its transcript. |

### Match

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `start_ms` | integer | yes | At least 0. |
| `end_ms` | integer | yes | At least 0. |
| `said_at` | [SaidAt](#saidat) | yes |  |
| `said_until` | [SaidUntil](#saiduntil) | yes |  |
| `text` | string | yes |  |

### Claim

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `text` | string | yes |  |
| `citations` | array of object | yes | Where it was said. Never empty. |
| `citations[].recording` | [Recording](#recording) | yes |  |
| `citations[].match` | [Match](#match) | yes | The time is that of the words the claim is based on. The text is the whole line. |

### PairedDevice

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `id` | [Id](#id) | yes |  |
| `name` | string | yes |  |
| `platform` | string | yes | `web` is a browser. A phone names its system, such as `ios`. |
| `paired_at` | [Time](#time) | yes |  |
| `last_seen_at` | [Time](#time) or null | yes | Right to the minute. Null if it was never seen after it was paired. |

### ToolToken

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `id` | [Id](#id) | yes |  |
| `name` | string | yes | Which tool it was made for. |
| `made_at` | [Time](#time) | yes |  |
| `last_used_at` | [Time](#time) or null | yes | Right to the minute. Null if no tool has used it. |

### PairingCode

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `id` | [Id](#id) | yes |  |
| `code` | string | yes | To type by hand. |
| `address` | string (uri) | yes | Where the device finds the server. |
| `link` | string (uri) | yes | The address with the code, which the QR code holds. |
| `qr` | array of string | yes | The QR code's rows, with `1` for a dark square and the light edge that scanners need. Draw it dark on light in dark mode too. Matches `^[01]+$`. |
| `expires_in_seconds` | integer | yes | At least 1. |

### PairingCodeUse

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `id` | [Id](#id) | yes |  |
| `device` | object or null | yes | The device that has used the code. It may have signed out or been revoked since, and `GET /v1/devices` says whether it has access. Null while nobody has used the code. |

### Storage

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `page_bytes` | integer | yes | The pages as the pendant sent them. They are in the database. At least 0. |
| `audio_bytes` | integer or null | yes | The audio files made from the pages. Null when they cannot be added up: the bucket they are in is out of reach or slow, or the server may not read their folder. Its log says which. At least 0. |
| `database_bytes` | integer or null | yes | The whole database: everyone's pages, transcripts and search. Null for an owner that is not the server's own. At least 0. |

### Jobs

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `waiting` | array of object | yes | The kinds that have anything to do. |
| `waiting[].kind` | [JobKind](#jobkind) | yes |  |
| `waiting[].waiting` | integer | yes | At least 0. |
| `waiting[].running` | integer | yes | At least 0. |
| `failed` | array of [FailedJob](#failedjob) | yes | The newest 100, newest first. |
| `failed_count` | integer | yes | All of them. At least 0. |

### JobKind

What the job does: `derive_recordings`, `transcribe`, `label_speakers`, `learn_voice`,
`summarize`, `add_chapters`, `recap`, `embed_segments` or `erase_deleted`, which waits until a
deletion can no longer be undone. More may come.

String.

### FailedJob

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `id` | [Id](#id) | yes |  |
| `kind` | [JobKind](#jobkind) | yes |  |
| `failed_at` | [Time](#time) | yes |  |
| `error` | string or null | yes | What the last try ended with. For whoever looks into it. |
| `day` | string (date) or null | yes | The day a recap is for. |
| `recording` | object or null | yes | The recording it is for. Null for work that is not about one. |

### Backups

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `restore_id` | [Id](#id) | yes |  |
| `state` | one of `ok`, `none`, `failed`, `late` | yes | The same as `backups` in `/healthz`. |
| `asked_at` | [Time](#time) or null | yes | When a backup was asked for that has not begun. If that was more than a minute ago, the backup service is not running. |
| `running_since` | [Time](#time) or null | yes | When the backup that is being made or checked began. |
| `last` | object or null | yes | The newest backup that is over. Null before the first. |
| `last_passed` | object or null | yes | The newest backup that a trial restore worked for. Null if there is none. |
| `every_hours` | number | yes | How often the server makes one by itself. At least 0. |
| `keep` | integer | yes | How many it keeps. At least 1. |

### Change

| Field | Type | Always there | Meaning |
| --- | --- | --- | --- |
| `id` | [Id](#id) | yes |  |
| `changed_at` | [Time](#time) | yes |  |
| `device_id` | [Id](#id) | yes | The device it was asked from. |
| `device_name` | string | yes | The name it had then. |
| `action` | one of `code_made`, `device_revoked`, `tool_revoked`, `job_retried`, `backup_asked` | yes |  |
| `subject` | string or null | yes | The name of the device or the tool that was revoked, or the kind of the job. Null for the others. |
