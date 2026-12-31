#!/usr/bin/env python3
import asyncio, json, os, ssl, stat, subprocess, sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SECRETS_PATH = os.path.join(BASE_DIR, "lutron_secrets.json")

def secure_write(path, content):
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)

async def main():
    bridge_ip = sys.argv[1].strip()
    key_path = os.path.join(BASE_DIR, "caseta.key")
    csr_path = os.path.join(BASE_DIR, "caseta.csr")
    cert_path = os.path.join(BASE_DIR, "caseta.crt")
    ca_path = os.path.join(BASE_DIR, "caseta-bridge.crt")

    os.chmod(key_path, stat.S_IRUSR | stat.S_IWUSR)
    with open(csr_path, "r", encoding="utf-8") as f:
        csr_pem = f.read()
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    ctx.load_cert_chain("lap_client.crt", "lap_client.key")

    print(f"Connecting to {bridge_ip}:8083...")
    reader, writer = await asyncio.wait_for(asyncio.open_connection(bridge_ip, 8083, ssl=ctx), timeout=5.0)
    print(">>> PRESS THE SMALL BLACK PAIRING BUTTON ON THE BACK OF YOUR LUTRON BRIDGE NOW <<<")

    req = {"Header": {"RequestType": "Execute", "Url": "/pair", "ClientMajorVersion": 1, "ClientMinorVersion": 1}, "Body": {"CommandType": "CSR", "Parameters": {"CSR": csr_pem, "DisplayName": "WajoPi Bridge", "DeviceUID": "000000000000", "Role": "Admin"}}}
    writer.write((json.dumps(req) + "\r\n").encode("utf-8"))
    await writer.drain()

    while True:
        line = await reader.readline()
        if not line:
            raise RuntimeError("Socket closed before pairing finished.")
        body = json.loads(line.decode("utf-8")).get("Body", {})
        if "SigningResult" in body:
            res = body["SigningResult"]
            secure_write(cert_path, res["Certificate"])
            secure_write(ca_path, res["RootCertificate"])
            break

    writer.close()
    await writer.wait_closed()
    if os.path.exists(csr_path):
        os.remove(csr_path)

    secrets = {"bridge_ip": bridge_ip, "keyfile": key_path, "certfile": cert_path, "ca_certs": ca_path, "http_port": 5064, "udp_port": 5065}
    secure_write(SECRETS_PATH, json.dumps(secrets, indent=2))
    print("Pairing complete!")

if __name__ == "__main__":
    asyncio.run(main())
