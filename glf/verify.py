"""First-pass email checks that need no paid service. The real mailbox check (SMTP on GitHub + free checker credits)
runs in the outreach engine after import; anything that comes back unsure is dropped there."""
import re
from .common import SKIP_MAIL, ROLE_JUNK, FREE_MAIL
SYNTAX = re.compile(r"^[a-z0-9._%+-]+@[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}$")
ROLE_INBOX = re.compile(r"^(info|contact|hello|office|sales|admin|enquiries|enquiry|reception|support|mail|team|general|geral|recepcao|bonjour|kontakt|secretaria|segreteria)@")
DISPOSABLE = {"mailinator.com", "guerrillamail.com", "10minutemail.com", "tempmail.com", "yopmail.com", "trashmail.com"}

def precheck(email):
    e = (email or "").strip().lower()
    if not e: return "none", "no email"
    if not SYNTAX.match(e): return "bad", "bad syntax"
    if SKIP_MAIL.search(e): return "bad", "hotmail/outlook/live (engine rule)"
    if ROLE_JUNK.search(e): return "bad", "role address not for sales"
    if e.split("@")[1] in DISPOSABLE: return "bad", "disposable"
    mx = ""
    try:
        import dns.resolver  # optional (dnspython)
        ans = dns.resolver.resolve(e.split("@")[1], "MX", lifetime=8)
        mx = " ".join(str(r.exchange).lower() for r in ans)
    except ImportError:
        pass
    except Exception:
        return "bad", "domain has no mail server"
    # Engine rule (owner, 29 Dec): role inboxes on Microsoft 365 often refuse outside mail after accepting it -> hold them
    if "protection.outlook.com" in mx and ROLE_INBOX.match(e):
        return "hold", "Microsoft 365 role inbox (engine rule: named personal address only)"
    return "pending", "free-mail address" if FREE_MAIL.search(e) else "ok to check"
