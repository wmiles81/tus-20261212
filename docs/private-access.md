# A second Mac or private browser

Coltrane remains the only company host. Its [local Desk and recovery procedure](first-release.md) stay available at `http://127.0.0.1:8765/`. TUS ships with remote access off. Installing either app creates no tunnel, TLS proxy or public listener.

## On Coltrane

1. Complete local Owner pairing, store the recovery secret offline and set the separate confirmation passphrase. Verify local login and rehearse recovery with an isolated company before enabling the network route. Never type terminal codes or recovery material into the second Mac.
2. Choose one dedicated DNS name on the Owner-controlled encrypted network. Restrict access to the enrolled network devices. Use a valid certificate trusted by those devices. Keep the name exclusive to TUS across **all ports** because browsers send cookies by host. Verify that the name resolves to the private interface from each device.
3. Configure an Owner-controlled reverse proxy on Coltrane. Bind TLS **only** to that encrypted network interface and approved port. Require the approved SNI and exact HTTP authority, including any nondefault port. Reject missing, duplicate, mismatched or loopback authorities before proxying. No catch-all route, public forwarding, plaintext listener or redirect. Forward only to `http://127.0.0.1:8765` with the approved Host preserved. Preserve Origin, cookies and TUS proof and CSRF headers. Strip incoming `Forwarded`, `X-Forwarded-*` and `X-Real-IP`; turn off automatic addition of those headers. Disable caching and request logging. Keep TLS keys outside TUS.
4. In the private service home (normally `~/Library/Application Support/TUS`), create a regular file named `remote.json`, readable only by the Owner (mode 600). Replace the example with the approved HTTPS origin.

   ```json
   {"origin":"https://desk.example.test"}
   ```

   Use lowercase ASCII DNS labels and an optional decimal port, for example `https://desk.example.test:8443`. Omit the default port from the proxy Host. Leave out credentials, paths, query strings, fragments and all other settings. The service reads this file for each private request. Missing, malformed or symlinked files disable the private route. A valid name alone cannot verify TLS or network isolation. The proxy and network controls enforce those boundaries. Uvicorn accepts only loopback connections and ignores proxy trust headers.
5. With an isolated company, check the local Desk still opens, private HTTPS works from an approved network device and no connection succeeds from outside the encrypted network. Check that an unapproved Host and forwarding headers sent directly to the backend are refused. Never enable a public endpoint to test this.

## Pair the app and browser separately

On the second Mac with the checkout and Swift toolchain, run

```sh
bash clients/mac/package.sh --client-only
open "$HOME/Applications/TUS.app"
```

This installs just the app. No Python environment, registry, login service or local setup is required. Do not run the host's start command. If an app already exists, quit it and move it aside first. On Coltrane the normal install remains `bash clients/mac/package.sh`.

1. Join the encrypted network. In **Setup and pairing**, enter the exact approved address, double-check the displayed name and port, and connect. For the browser, visit that same HTTPS address directly. Never proceed past a certificate warning.
2. From **Access** on a trusted management device, choose a name, machine ID and role. Start with **companion** for inspection. Restrict scope if needed. Check the displayed permissions and confirm with the Owner passphrase. Enter the single-use code on the new device within five minutes.
3. Repeat with a fresh code for each app or browser profile. Reuse the same machine ID on the same physical Mac. Confirm the device identifier, allowed actions, connection and last verified update on each Desk. Only a different authorized device can raise limits.
4. Test revocation on isolated records. Open a preview in each client. Revoke just the app from a management device and request the preview again. Expect denial, a redacted audit entry and continued browser and local access. Previously downloaded data cannot be recalled. Marking the whole machine lost instead revokes both enrollments.
5. Disconnect the private network and verify both remote clients lose access. Inspect any unconfirmed action in history on reconnect. The client never falls back to localhost or queues offline approvals.

## Disable or change the route

Stop the private proxy and remove `remote.json` from the service home. Keep using Coltrane locally. Disabling the route does **not** revoke sessions. Revoke unused enrollments before restoring or replacing an address. A different origin requires fresh pairing. Use **Setup and pairing** to correct an address. After restoring onto an isolated replacement authority, complete local recovery and verify the network configuration again before registering an origin.
