# One-off check: can this machine open outbound port 25 to mail servers? Connects, reads the greeting code, says QUIT. Sends nothing.
import socket as S
for h in ["gmail-smtp-in.l.google.com", "hotmail-com.olc.protection.outlook.com", "mx.zoho.com"]:
    try:
        s = S.create_connection((h, 25), 10); print(h, "OPEN", s.recv(3)); s.send(b"QUIT\r\n"); s.close()
    except Exception as e:
        print(h, "BLOCKED", type(e).__name__)
