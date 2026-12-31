#!/usr/bin/env python3
import asyncio, json, os, stat, subprocess, sys
sys.path.insert(0, "venv/lib/python3.11/site-packages")

# Stub out cryptography so pylutron_caseta imports cleanly on Buster
import fix_stub

from pylutron_caseta import pairing

def _openssl_csr():
    subprocess.run(["openssl", "genrsa", "-out", "caseta.key", "2048"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["openssl", "req", "-new", "-key", "caseta.key", "-out", "caseta.csr", "-subj", "/CN=pylutron-caseta"], check=True)
    return open("caseta.key").read(), open("caseta.csr").read()

pairing._generate_private_key_and_csr = _openssl_csr

async def main():
    ip = sys.argv[1]
    print(f"Pairing with {ip} via pylutron_caseta.async_pair...")
    print(">>> PRESS THE SMALL BLACK BUTTON ON THE BACK OF YOUR LUTRON BRIDGE NOW <<<")
    res = await pairing.async_pair(ip)
    for fn, content in [("caseta.key", res["key"]), ("caseta.crt", res["cert"]), ("caseta-bridge.crt", res["ca"])]:
        with open(fn, "w") as f: f.write(content)
        os.chmod(fn, 0o600)
    d = os.getcwd()
    secrets = {"bridge_ip": ip, "keyfile": f"{d}/caseta.key", "certfile": f"{d}/caseta.crt", "ca_certs": f"{d}/caseta-bridge.crt", "http_port": 5064, "udp_port": 5065}
    with open("lutron_secrets.json", "w") as f: json.dump(secrets, f, indent=2)
    os.chmod("lutron_secrets.json", 0o600)
    print("PAIRING SUCCEEDED!")

asyncio.run(main())
