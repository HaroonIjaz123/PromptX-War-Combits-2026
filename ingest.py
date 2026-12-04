#!/usr/bin/env python3
"""Email ingestion (plain code, no model calls): turns emails into one plain-text pack that relief.py reads.

  python3 ingest.py mail1.eml mail2.eml inbox.mbox -o packs/email.txt   # from email files
  python3 ingest.py -o packs/email.txt                                   # from the inbox (IMAP, read-only)
  python3 relief.py packs/email.txt                                      # then the same one command as always

IMAP settings come from .env only (never typed in code): IMAP_HOST, IMAP_USER, IMAP_PASSWORD,
optional IMAP_FOLDER (INBOX), IMAP_SEARCH (ALL, e.g. 'SINCE 01-Dec-2026'), IMAP_LIMIT (50).
Originals are kept as written (English or Roman Urdu). Unknown sender or date is written as 'unknown', never guessed."""
import email, email.policy, email.utils, mailbox, os, re, sys
from html import unescape

BASE = os.path.dirname(os.path.abspath(__file__))

def load_env():
    env = os.path.join(BASE, ".env")
    if os.path.exists(env):
        for line in open(env, encoding="utf-8"):
            k, sep, v = line.strip().partition("=")
            if sep and not k.startswith("#"): os.environ.setdefault(k, v.strip().strip('"'))

def body_text(msg):
    """Plain-text body; HTML only if there is no plain part. Attachments are named, not read."""
    plain, html, files = [], [], []
    for part in msg.walk() if msg.is_multipart() else [msg]:
        if part.is_multipart(): continue
        name = part.get_filename()
        if name or part.get_content_disposition() == "attachment":
            files.append(name or "unnamed"); continue
        try:
            text = part.get_content()
        except Exception:
            text = (part.get_payload(decode=True) or b"").decode(part.get_content_charset() or "utf-8", "replace")
        (plain if part.get_content_type() == "text/plain" else html if part.get_content_type() == "text/html" else []).append(text)
    text = "\n".join(plain) or re.sub(r"<[^>]+>", " ", unescape("\n".join(html)))
    return text, files

def clean(text):
    """Drop quoted replies and signatures; no blank lines inside (one email = one block in the pack)."""
    out = []
    for line in text.replace("\r", "").split("\n"):
        if re.match(r"^\s*On .{3,200} wrote:\s*$", line) or re.match(r"^-{2,}\s*(Original|Forwarded) Message", line, re.I): break
        if line.strip() in ("--", "-- "): break  # signature starts
        if line.lstrip().startswith(">"): continue
        if line.strip(): out.append(" ".join(line.split()))
    return "\n".join(out)

def parse(msg):
    name, addr = email.utils.parseaddr(str(msg.get("From", "")))
    sender = name or addr or "unknown"
    try:
        d = email.utils.parsedate_to_datetime(str(msg.get("Date")))
        date, key = d.strftime("%d %b %Y %H:%M"), d.timestamp()
    except Exception:
        date, key = "unknown", float("inf")  # unknown dates go last, in input order
    text, files = body_text(msg)
    body = clean(text)
    plain = body  # what the sender wrote; used for duplicate checks
    if files: body += ("\n" if body else "") + "[attachments, not read: " + ", ".join(files) + "]"
    return {"sender": sender, "date": date, "key": key, "subject": " ".join(str(msg.get("Subject", "")).split()), "body": body, "plain": plain}

def norm(s):
    """For duplicate checks only: lower case, no numbering, no punctuation or extra spaces."""
    s = re.sub(r"^\s*\d+[.)]\s*", "", s.lower())
    return " ".join(re.sub(r"[^\w\s]", " ", s).split())

def from_files(paths):
    for p in paths:
        if p.lower().endswith(".mbox"):
            for m in mailbox.mbox(p, factory=lambda f: email.message_from_binary_file(f, policy=email.policy.default)):
                yield m
        else:
            with open(p, "rb") as f:
                yield email.message_from_binary_file(f, policy=email.policy.default)

def from_imap():
    """Read-only: the folder is opened with readonly=True, so nothing is marked read, moved or deleted."""
    import imaplib
    load_env()
    host, user, pw = (os.environ.get(k) for k in ("IMAP_HOST", "IMAP_USER", "IMAP_PASSWORD"))
    if not (host and user and pw):
        sys.exit("IMAP is not set up: add IMAP_HOST, IMAP_USER and IMAP_PASSWORD to .env (never to code).")
    imap = imaplib.IMAP4_SSL(host, timeout=20)
    try:
        imap.login(user, pw)
        imap.select(os.environ.get("IMAP_FOLDER", "INBOX"), readonly=True)
        _, ids = imap.search(None, *os.environ.get("IMAP_SEARCH", "ALL").split())
        for i in ids[0].split()[-int(os.environ.get("IMAP_LIMIT", "50")):]:
            _, data = imap.fetch(i, "(BODY.PEEK[])")  # PEEK: do not mark as read
            yield email.message_from_bytes(data[0][1], policy=email.policy.default)
    finally:
        try: imap.logout()
        except Exception: pass

def is_email(m):
    """A real email has headers (even just Content-Type); random bytes have none."""
    return bool(m.keys())

def build(messages, earlier=None):
    """(pack text, report lines). Sorted by date; same sender + same text is kept once.
    earlier: keys of emails already applied to this plan (a list, updated in place) so a re-sent email is not applied twice."""
    earlier = [] if earlier is None else earlier
    msgs = [m for m in messages if is_email(m)]
    items = sorted((dict(parse(m), i=i) for i, m in enumerate(msgs)), key=lambda x: (x["key"], x["i"]))
    seen, kept, report = {}, [], [] if len(msgs) == len(messages) else [f"skipped {len(messages) - len(msgs)} file part(s) that are not emails"]
    for x in items:
        if not x["body"]:
            report.append(f"skipped empty email from {x['sender']} ({x['date']})"); continue
        k = (norm(x["sender"]), norm(re.sub(r"^(re|fwd?):\s*", "", x["subject"], flags=re.I) + " " + x["plain"]))
        if k in seen:
            report.append(f"merged duplicate: email from {x['sender']} ({x['date']}) repeats message {seen[k]}"); continue
        if "|".join(k) in earlier:
            report.append(f"merged duplicate: email from {x['sender']} ({x['date']}) was already applied earlier"); continue
        kept.append(x); seen[k] = len(kept); earlier.append("|".join(k))
    blocks = [f"{n}. From: {x['sender']}, email, {x['date']}\n" + (f"Subject: {x['subject']}\n" if x["subject"] else "") + x["body"]
              for n, x in enumerate(kept, 1)]
    report.insert(0, f"{len(kept)} message(s) written from {len(items)} email(s)")
    if not msgs: report.insert(0, "no email headers found")
    return "\n\n".join(blocks) + ("\n" if blocks else ""), report

def main(argv):
    out = "packs/email.txt"
    if "-o" in argv:
        i = argv.index("-o"); out = argv[i + 1]; argv = argv[:i] + argv[i + 2:]
    msgs = list(from_files(argv) if argv else from_imap())
    text, report = build(msgs)
    if not text.strip():
        sys.exit("No email text found; nothing written.")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    open(out, "w", encoding="utf-8").write(text)
    print("\n".join(report) + f"\nWritten: {out}\nNext: python3 relief.py {out}")

if __name__ == "__main__":
    main(sys.argv[1:])
