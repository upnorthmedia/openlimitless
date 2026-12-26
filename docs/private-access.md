# Reach your server privately

The server listens only on the computer it runs on, at `http://127.0.0.1:8080`. The iPhone app and browsers connect over HTTPS, so something on that computer has to give the server a private `https` address. Use one of these:

- [Tailscale](#tailscale): the least to set up, and it works away from home.
- [Your own HTTPS proxy](#your-own-https-proxy): if you already run one, or don't want another service.

Don't open a port on your router for either of them, and don't change `127.0.0.1` in `compose.yaml`. The server holds recordings of people's conversations, so only your own devices should be able to connect to it.

On Linux, use Docker Engine 28 or newer. With an older one, other computers on the same network can reach a port that is published on `127.0.0.1` only ([moby#45610](https://github.com/moby/moby/issues/45610)).

## Tailscale

[Tailscale](https://tailscale.com) connects your own devices in a private network, called a tailnet. Its Serve feature gives the server an address such as `https://recorder.tail0a1b2.ts.net` that only the tailnet can open.

Once for the tailnet:

1. Open the [DNS page](https://login.tailscale.com/admin/dns) of Tailscale's admin console.
2. Turn on MagicDNS, if it is off.
3. Under HTTPS Certificates, choose Enable HTTPS. Each computer that gets a certificate has its name published in a public list, so first rename a computer whose name you'd rather keep to yourself. The list gives nobody access.

On the computer the server runs on:

1. Install Tailscale and sign in.
2. Run `server/scripts/setup`. It finds the address and writes it to `.env`.
3. Start the server, or start it again so that it reads the address: `docker compose up --detach --wait`
4. Turn on Serve: `tailscale serve --bg 8080`

`--bg` keeps Serve on after a restart. On Linux, put `sudo` in front of the command. On a Mac without the `tailscale` command, use `/Applications/Tailscale.app/Contents/MacOS/Tailscale` instead. If you changed `OPENLIMITLESS_PORT`, give that port instead of 8080.

On the iPhone, install Tailscale, sign in to the same tailnet and leave it connected. Then [check it](#check-it), and connect the app with `docker compose exec api openlimitless pair`.

`tailscale serve status` shows what is served. It should say `tailnet only`. `tailscale serve --https=443 off` turns it off.

- **Something else already uses Serve on this computer:** give the server another port with `tailscale serve --bg --https=8443 8080`, and add `:8443` to `OPENLIMITLESS_PUBLIC_URL` in `.env`.
- **Your tailnet has access rules:** they apply to Serve too. The phone needs to reach port 443 of this computer, or the port you chose.
- **Never use `tailscale funnel` for this server.** Funnel looks almost the same as Serve, but opens the address to the whole internet.

## Your own HTTPS proxy

Run the proxy on the same computer as the server, not in a container of its own, because `127.0.0.1` inside a container is a different place. It has to:

- answer over HTTPS with a certificate the iPhone trusts
- pass everything on to `http://127.0.0.1:8080`
- let requests of 4 MiB through, which is the largest upload the phone sends
- be reachable only from your home network or your VPN

With [Caddy](https://caddyserver.com), this is the whole Caddyfile:

```caddyfile
recorder.example.com {
	tls internal
	reverse_proxy 127.0.0.1:8080
}
```

`tls internal` signs the certificate with an authority of Caddy's own, which the iPhone has to be told to trust:

1. Send `pki/authorities/local/root.crt` from [Caddy's data folder](https://caddyserver.com/docs/conventions#data-directory) to the iPhone, and open it there.
2. Install it in Settings > General > VPN & Device Management.
3. Turn it on in Settings > General > About > Certificate Trust Settings.

If you have a certificate for the name from a public authority, use `tls <certificate file> <key file>` instead and skip those steps.

With nginx, raise its upload limit, which is 1 MB unless you change it:

```nginx
server {
    listen 443 ssl;
    server_name recorder.example.com;
    ssl_certificate     /etc/nginx/recorder.crt;
    ssl_certificate_key /etc/nginx/recorder.key;
    client_max_body_size 5m;

    location / {
        proxy_pass http://127.0.0.1:8080;
    }
}
```

Then make the name lead to this computer's private address, in your router's or your VPN's DNS. Run `server/scripts/setup` in a terminal and type the address when it asks. If `.env` already has another `OPENLIMITLESS_PUBLIC_URL`, change that line. Start the server again so that it reads the address: `docker compose up --detach --wait`

Then check it, and connect the app with `docker compose exec api openlimitless pair`.

## Check it

Open `https://<your address>/healthz` in Safari on the iPhone. It should show `"status":"ok"`.

On a computer, open `https://<your address>` in a browser. It asks for a code to sign in, from `docker compose exec api openlimitless pair`. With Tailscale, that computer needs it too, signed in to the same tailnet. With a certificate from Caddy's own authority, the computer has to trust `root.crt` as well.

Then make sure there is no other way in. From another computer on the same network, this has to fail:

```sh
curl http://<the server's network address>:8080/healthz
```

## The address in `.env`

`OPENLIMITLESS_PUBLIC_URL` is the address the server puts in the QR code that connects a phone, and in what it gives [Claude and other tools](mcp.md). It starts with `https://` and has nothing after the name, except a port if you need one. `server/scripts/setup` never changes it once it is there. After you change it, run `docker compose up --detach --wait` and connect each phone again.
