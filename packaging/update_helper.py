#!/usr/bin/python3 -I
"""Privileged, single-purpose update helper. Invoked via an explicit polkit action.

Caller provides exactly one stable version, never a path, URL, hash, command,
environment, package choice, or authorization token. Distribution trust is the
pinned public GitHub repository plus HTTPS and its release-asset SHA-256 digests.
"""
from contextlib import closing
from dataclasses import dataclass
import fcntl
import hashlib
import hmac
import json
import os
from pathlib import Path
import platform
import re
import ssl
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

NAME = "ak820-stock-studio"
REPO = "MrQuster/AK820-Stock-Studio"
GITHUB = "https://github.com/" + REPO
API = "https://api.github.com/repos/" + REPO + "/releases/latest"
PACKAGE_MAX = 64 * 1024 * 1024
MANIFEST_MAX = 64 * 1024
API_MAX = 1024 * 1024
TIME_LIMIT = 180.0
PACMAN = "/usr/bin/pacman"
CAFILE = "/etc/ssl/certs/ca-certificates.crt"
LOCK = "/run/ak820-stock-studio-update.lock"
VERSION_RE = re.compile(r"(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})", re.ASCII)
HASH_RE = re.compile(r"[a-f0-9]{64}", re.ASCII)
REDIRECT_HOSTS = {"release-assets.githubusercontent.com", "objects.githubusercontent.com", "github-releases.githubusercontent.com"}

class UpdateError(RuntimeError):
    pass

def parsed_version(value):
    if not isinstance(value, str) or VERSION_RE.fullmatch(value) is None:
        raise UpdateError("Invalid stable release version")
    return tuple(int(piece) for piece in value.split("."))

def package_name(version):
    parsed_version(version)
    return f"{NAME}-{version}-1-x86_64.pkg.tar.zst"

def release_url(version, name):
    parsed_version(version)
    return f"{GITHUB}/releases/download/v{version}/{name}"

def stable_newer(target, installed):
    lhs = parsed_version(target)
    if not isinstance(installed, str):
        raise UpdateError("Cannot identify installed package version")
    base, sep, release = installed.rpartition("-")
    if sep != "-" or not release.isascii() or not release.isdecimal():
        raise UpdateError("Unknown installed package version format")
    if lhs <= parsed_version(base):
        raise UpdateError("Selected update is not newer than installed package")

@dataclass(frozen=True)
class Asset:
    name: str
    size: int
    digest: str
    url: str

def decode_json(raw):
    def unique(pairs):
        out = {}
        for key,value in pairs:
            if key in out: raise UpdateError("Duplicate release metadata field")
            out[key] = value
        return out
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise UpdateError("Invalid release metadata") from exc

def asset_sha(value):
    if not isinstance(value, str) or not value.startswith("sha256:") or not HASH_RE.fullmatch(value[7:]):
        raise UpdateError("Release asset has no valid GitHub SHA-256 digest")
    return value[7:]

def validate_release(raw, target, installed):
    stable_newer(target, installed)
    release = decode_json(raw)
    if (not isinstance(release, dict) or release.get("draft") is not False or release.get("prerelease") is not False
        or release.get("tag_name") != "v" + target or release.get("html_url") != GITHUB + "/releases/tag/v" + target):
        raise UpdateError("Latest stable release changed or is not from the expected repository")
    assets = release.get("assets")
    if not isinstance(assets, list) or len(assets) > 200:
        raise UpdateError("Invalid release asset list")
    def find(name, cap):
        found = [a for a in assets if isinstance(a, dict) and a.get("name") == name]
        if len(found) != 1:
            raise UpdateError("Missing or ambiguous release asset")
        a = found[0]; url=release_url(target,name)
        if (a.get("state") != "uploaded" or a.get("browser_download_url") != url
                 or type(a.get("size")) is not int or not 1 <= a["size"] <= cap):
            raise UpdateError("Unexpected release asset origin, state, or size")
        return Asset(name,a["size"],asset_sha(a.get("digest")),url)
    return find(package_name(target), PACKAGE_MAX), find("SHA256SUMS", MANIFEST_MAX)

def verify_manifest(raw, expected):
    try:
        text=raw.decode("ascii")
    except UnicodeError as exc:
        raise UpdateError("Invalid release SHA256SUMS") from exc
    seen={}
    for line in text.splitlines():
        if not line.strip(): continue
        m=re.fullmatch(r"([a-f0-9]{64}) [ *]([A-Za-z0-9_.-]{1,160})",line,re.ASCII)
        if not m or m[2] in seen:
            raise UpdateError("Invalid or ambiguous release SHA256SUMS")
        seen[m[2]]=m[1]
    if not hmac.compare_digest(seen.get(expected.name,""),expected.digest):
        raise UpdateError("Release manifest does not match GitHub asset digest")

def allowed_redirect(url):
    try:
        u=urllib.parse.urlsplit(url)
        return bool(u.scheme=="https" and u.hostname in REDIRECT_HOSTS and u.port in (None,443)
                    and not u.username and not u.password and not u.fragment and u.path.startswith("/"))
    except ValueError:
        return False

class Redirects(urllib.request.HTTPRedirectHandler):
    max_redirections=3
    max_repeats=1
    def __init__(self, asset):
        super().__init__(); self.asset=asset
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not self.asset or not allowed_redirect(newurl):
            raise UpdateError("Blocked unexpected redirect")
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def fetch(url, cap, *, asset=False, destination=None, deadline=None):
    """Bounded download from a fixed authenticated origin, no proxy/env hooks."""
    if deadline is None: deadline=time.monotonic()+TIME_LIMIT
    ctx=ssl.create_default_context(cafile=CAFILE)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPSHandler(context=ctx),Redirects(asset))
    request=urllib.request.Request(url,headers={
        "User-Agent":"AK820-Stock-Studio-Updater/1",
        "Accept":"application/octet-stream" if asset else "application/vnd.github+json",
        "Accept-Encoding":"identity",
        "X-GitHub-Api-Version":"2022-11-28",
    })
    digest=hashlib.sha256(); total=0; buf=bytearray() if destination is None else None
    with opener.open(request,timeout=max(1,min(10,deadline-time.monotonic()))) as response:
        if response.status!=200 or (response.getheader("Content-Encoding","identity")!="identity"):
            raise UpdateError("Unexpected response type")
        length=response.getheader("Content-Length")
        if length is not None:
            if not length.isascii() or not length.isdecimal() or int(length)>cap:
                raise UpdateError("Response exceeds size limit")
        while True:
            if time.monotonic()>=deadline: raise UpdateError("Download timed out")
            data=response.read(min(65536,cap-total+1))
            if not data:break
            total+=len(data)
            if total>cap:raise UpdateError("Response exceeds size limit")
            digest.update(data)
            if destination is not None:destination.write(data)
            else:buf.extend(data)
    if length is not None and total!=int(length):raise UpdateError("Incomplete response")
    return (bytes(buf) if buf is not None else None,total,digest.hexdigest())

def fetch_asset(asset, deadline, destination=None):
    data,n,sha=fetch(asset.url,asset.size,asset=True,destination=destination,deadline=deadline)
    if n!=asset.size or not hmac.compare_digest(sha,asset.digest):
        raise UpdateError("Downloaded release asset failed size or SHA-256 verification")
    return data

def pacman_output(*args):
    done=subprocess.run([PACMAN,*args],check=True,text=True,capture_output=True,timeout=15)
    if len(done.stdout)>65536:raise UpdateError("Unexpected pacman output")
    return done.stdout

def installed_version():
    fields=pacman_output("-Q","--",NAME).strip().split()
    if len(fields)!=2 or fields[0]!=NAME:
        raise UpdateError("Package is not installed or could not be identified")
    return fields[1]

def verify_package(path,target):
    wanted=target+"-1"
    if pacman_output("-Qp","--",str(path)).strip()!=NAME+" "+wanted:
        raise UpdateError("Package name or version differs from selected release")
    values=dict()
    for line in pacman_output("-Qip","--",str(path)).splitlines():
        key,sep,value=line.partition(":")
        if sep and key.strip() in ("Name","Version","Architecture"):
            if key.strip() in values:raise UpdateError("Ambiguous package metadata")
            values[key.strip()]=value.strip()
    if values!={"Name":NAME,"Version":wanted,"Architecture":"x86_64"}:
        raise UpdateError("Package metadata or architecture mismatch")

def private_lock():
    fd=os.open(LOCK,os.O_CREAT|os.O_CLOEXEC|os.O_NOFOLLOW|os.O_RDWR,0o600)
    try:
        info=os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1 or info.st_mode&0o077):
            raise UpdateError("Invalid updater lock")
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        return fd
    except BaseException:
        os.close(fd);raise

def update(target):
    current=installed_version()
    stable_newer(target,current)
    deadline=time.monotonic()+TIME_LIMIT
    print("Checking the selected GitHub release…",flush=True)
    raw,_,_=fetch(API,API_MAX,deadline=deadline)
    pkg,manifest=validate_release(raw,target,current)
    print("Verifying the published SHA-256 manifest…",flush=True)
    verify_manifest(fetch_asset(manifest,deadline),pkg)
    with tempfile.TemporaryDirectory(prefix="ak820-update-",dir="/var/tmp") as dirname:
        directory=Path(dirname)
        info=directory.stat()
        if info.st_uid!=0 or not stat.S_ISDIR(info.st_mode) or info.st_mode&0o077:
            raise UpdateError("Update directory is not private and root-owned")
        path=directory/pkg.name
        print("Downloading and verifying the package…",flush=True)
        with path.open("xb") as file:
            fetch_asset(pkg,deadline,file)
            file.flush();os.fsync(file.fileno())
        verify_package(path,target)
        # Re-read version immediately before handing over to the package manager.
        stable_newer(target,installed_version())
        print("Installing verified AK820 Stock Studio update…",flush=True)
        subprocess.run([PACMAN,"-U","--noconfirm","--needed","--",str(path)],check=True,stdin=subprocess.DEVNULL)
        if installed_version()!=target+"-1":
            raise UpdateError("Package manager did not report the selected version")
    print("Update installed. The application will restart.",flush=True)

def main(argv=None):
    argv=list(sys.argv[1:] if argv is None else argv)
    try:
        if len(argv)!=1:raise UpdateError("Exactly one target release version is required")
        target=argv[0];parsed_version(target)
        uid=os.environ.get("PKEXEC_UID","")
        if os.getuid()!=0 or os.geteuid()!=0 or not uid.isascii() or not uid.isdecimal() or int(uid)<=0:
            raise UpdateError("Run this helper through the application’s authenticated polkit action")
        if platform.machine()!="x86_64" or not Path("/etc/arch-release").is_file():
            raise UpdateError("Only Arch Linux x86_64 is supported")
        os.umask(0o077);os.chdir("/")
        os.environ.clear();os.environ.update(PATH="/usr/bin:/bin",HOME="/root",LANG="C",LC_ALL="C")
        fd=private_lock()
        try:update(target)
        finally:os.close(fd)
        return 0
    except (UpdateError, OSError, subprocess.SubprocessError, urllib.error.URLError, ValueError, OverflowError) as exc:
        print("Update failed: "+str(exc),file=sys.stderr,flush=True)
        return 1

if __name__=="__main__":
    raise SystemExit(main())
