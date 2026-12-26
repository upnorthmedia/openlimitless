# The server's API

- [API reference](reference.md): every route, its parameters, answers and examples.
- [openapi.yaml](openapi.yaml): the OpenAPI 3.1 description the reference is built from, with [examples](examples).

The iPhone app and the web app use nothing else, so anything they do, a script can do.

## Make a first call

On the server's own computer, in the `openlimitless` folder, make a pairing code for the script:

```sh
docker compose exec api openlimitless pair --address http://localhost:8080
```

Trade the code it prints for a token. A code works once, within 10 minutes. The token is shown only in this answer.

```sh
curl -s http://127.0.0.1:8080/v1/pair \
  -H 'Content-Type: application/json' \
  -d '{"code": "<code>", "device_name": "my script", "platform": "script", "app_version": "1"}'
```

Keep the token. It can read every recording until you revoke it.

```sh
TOKEN=<token>
curl -s http://127.0.0.1:8080/v1/me -H "Authorization: Bearer $TOKEN"
curl -s http://127.0.0.1:8080/v1/recordings -H "Authorization: Bearer $TOKEN"
curl -s "http://127.0.0.1:8080/v1/search?q=dentist" -H "Authorization: Bearer $TOKEN"
```

Take an `id` from the list of recordings for its transcript and its audio, an Ogg file with Opus in it:

```sh
curl -s http://127.0.0.1:8080/v1/recordings/<id>/transcript -H "Authorization: Bearer $TOKEN"
curl -s -o recording.ogg http://127.0.0.1:8080/v1/recordings/<id>/audio -H "Authorization: Bearer $TOKEN"
```

Or take recordings out as a zip, as [export.md](../export.md) describes:

```sh
curl -s -o recordings.zip "http://127.0.0.1:8080/v1/export?from=2026-12-01" -H "Authorization: Bearer $TOKEN"
```

With a [language model](../summaries.md) set up, ask a question about what was said. The answer names the recording and the millisecond behind each sentence, and can take minutes with a slow model:

```sh
curl -s http://127.0.0.1:8080/v1/ask -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"question": "What did I want to do about my teeth?"}'
```

From another computer, use the server's [private https address](../private-access.md) in place of `http://127.0.0.1:8080`.

When you are done with a token, find its device and revoke it:

```sh
docker compose exec api openlimitless devices list
docker compose exec api openlimitless devices revoke <id>
```
