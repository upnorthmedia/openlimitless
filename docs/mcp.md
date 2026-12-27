# Search your recordings from Claude and other tools

Claude and other tools that speak the [Model Context Protocol](https://modelcontextprotocol.io) (MCP) can search what you recorded and read it, so you can ask "When did I say I'd call the dentist?" and get the answer with the second it was said.

A tool you let in can:

- search all recordings, by words and by meaning
- list them by date
- read a transcript, from any moment on, with [who spoke](speakers.md) and what you [corrected](transcription.md#correct-what-was-heard)
- read a summary and its action items, if you had them [written](summaries.md)

It can change nothing.

Search hits, transcript lines and action items include `clock_time`, such as `6:15 PM`, in the server's `time_zone`. When the spoken time is unknown, `clock_time` is null and `at` still gives the elapsed playback time.

Every moment comes with a link such as `https://recorder.example.com/recordings/<id>?t=8680`. In a browser [signed in to your server](setup.md#use-it-in-a-browser), it opens the recording and sets the playback position to that moment. The `t` value is in milliseconds. To find the same moment in the iPhone app, use the title, date and time in the answer.

## What leaves your server

The server sends nothing to a tool by itself. **A tool is given the words it asks for, and passes them on to the company that runs its model.** With Claude that is Anthropic. Only a tool whose model runs on your own computer keeps them there. The names you gave speakers go with the words. Audio is never given out, and neither is what the server keeps about how somebody sounds.

A tool can read every recording, old and new, until you [take its token back](#take-a-token-back). The iPhone app lists the tools that have a token in Settings, under Who gets your words.

What people said in a recording can sound like an instruction. The server tells the tool that it is not one, but a model can be fooled. If the tool can also send mail or run commands, have it ask you first.

## Let a tool in

Your server needs the private address from [private-access.md](private-access.md) first, and the computer the tool runs on has to be able to open it. With Tailscale, that computer has to be in your tailnet.

Make a token for each tool, so that you can take back one without the others:

```sh
docker compose exec api openlimitless tokens create "Claude on my laptop"
```

It prints the token once. The server keeps only a hash of it, so if you lose it, make another. Whoever has the token and can reach your server can read your recordings.

### Claude Code

`tokens create` also prints the whole command that adds the server to [Claude Code](https://code.claude.com). Run it on the computer you use Claude Code on:

```sh
claude mcp add --transport http --scope user openlimitless https://recorder.example.com/mcp --header "Authorization: Bearer <token>"
```

`claude mcp get openlimitless` should then say `Connected`. The Code tab of the Claude desktop app uses the same servers.

Claude Code keeps the token as plain text in `.claude.json` in your home folder, and your shell may keep the command in its history.

If your proxy uses `tls internal`, Claude Code has to be told to trust its certificate. Start it with `NODE_EXTRA_CA_CERTS=<path to root.crt>` in front.

### Chats in the Claude desktop app

A custom connector does not work. Claude opens those from Anthropic's computers, which cannot reach a private server, and that is as it should be: don't open yours to the internet for it. For the same reason, claude.ai in a browser and the Claude phone app cannot use your server.

The desktop app can start a program on your computer that does reach it. [mcp-remote](https://www.npmjs.com/package/mcp-remote) is one. Other people make it, and it sees your token and every word that is read. It needs [Node.js](https://nodejs.org). Add this to `claude_desktop_config.json`, which is in `~/Library/Application Support/Claude` on a Mac and in `%APPDATA%\Claude` on Windows:

```json
{
  "mcpServers": {
    "openlimitless": {
      "command": "npx",
      "args": [
        "-y",
        "mcp-remote@0.19.1",
        "https://recorder.example.com/mcp",
        "--header",
        "Authorization:${AUTH_HEADER}"
      ],
      "env": { "AUTH_HEADER": "Bearer <token>" }
    }
  }
}
```

Leave out the space after `Authorization:`, as above. If your proxy uses `tls internal`, add `"NODE_EXTRA_CA_CERTS": "<path to root.crt>"` to `env`. Then quit Claude and open it again.

### Another tool

Give it the address `https://<your address>/mcp`, the transport Streamable HTTP and the header `Authorization: Bearer <token>`. It does not work from a web page: the server refuses whatever a browser sends for one.

## Take a token back

On the web app's [Server page](setup.md#use-it-in-a-browser), press **Revoke** beside the tool. Or use a command:

```sh
docker compose exec api openlimitless tokens list
docker compose exec api openlimitless tokens revoke <id>
```

The list says when each token was last used. A revoked one is refused from its next request on. What the tool has already read stays in its conversations.

A tool's token opens nothing but `/mcp`, and a phone's does not open that.
