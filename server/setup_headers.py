#!/usr/bin/env python3
"""Turn raw copied request headers (a text file) into the login file the server uses, then delete the text file.
Usage inside the container: python setup_headers.py /data/ytm-headers.txt
Nothing is printed except success or failure."""
import os, re, sys

def curl_to_headers(text):
    """Chrome's "Copy as cURL" -> plain "name: value" header lines. Plain header text is returned unchanged."""
    import re
    if not text.lstrip().startswith("curl"):
        return text
    text = text.replace("\\\n", " ")
    lines = [m.group(1) for m in re.finditer(r"(?:-H|--header)\s+'((?:[^'\\]|\\.)*)'", text)]
    lines = [l for l in lines if not l.startswith(":")]
    ck = re.search(r"(?:-b|--cookie)\s+'([^']*)'", text)
    if ck and not any(l.lower().startswith("cookie:") for l in lines):
        lines.append("cookie: " + ck.group(1))
    return "\n".join(lines)


def main():
    if len(sys.argv) != 2 or not os.path.exists(sys.argv[1]):
        sys.exit("Usage: python setup_headers.py /data/ytm-headers.txt")
    import ytmusicapi
    raw = curl_to_headers(open(sys.argv[1]).read())
    dest = os.environ.get("AUTH_FILE", "/data/headers_auth.json")
    ytmusicapi.setup(filepath=dest, headers_raw=raw)
    os.chmod(dest, 0o600)
    os.remove(sys.argv[1])
    print("Login file written to", dest, "and the raw headers file was deleted.")

if __name__ == "__main__":
    main()
