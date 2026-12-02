"""Stage 1, step 0: downloads the CFPB complaint CSV and unzips it to data/complaints.csv.

The file is large (~370 MB zipped, ~6 GB unzipped) and the CFPB refreshes it daily, so:

- Snapshot by default: if data/complaints.csv already exists, nothing is downloaded.
  Experiments must all run on the same copy; pass --refresh to replace it on purpose.
- Survives a flaky connection: every network read has a timeout, and a dropped
  connection is retried with a growing wait (5 s, 10 s, 20 s, ... up to 5 min). Each
  retry resumes from the last byte received (HTTP Range), so nothing is downloaded twice.
- Never leaves a half-written file under a real name: the download goes to
  complaints.csv.zip.part and the CSV to complaints.csv.tmp; each is renamed only once
  it is complete and verified.
- Records the snapshot: data/snapshot.json holds the source URL, the server's
  Last-Modified date and the download time. load.py copies it into the database.

Run from the project root:
    uv run python -m pipeline.download              # download only if the CSV is missing
    uv run python -m pipeline.download --refresh    # replace the snapshot with today's file
"""

import argparse
import json
import shutil
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from pathlib import Path

URL = "https://files.consumerfinance.gov/ccdb/complaints.csv.zip"
DATA_DIR = Path(__file__).resolve().parents[1] / "data"
CSV_NAME = "complaints.csv"
SNAPSHOT_NAME = "snapshot.json"

READ_TIMEOUT_S = 60           # a read that stalls longer than this counts as a dropped connection
CHUNK_BYTES = 1024 * 1024     # 1 MiB per read
MAX_FAILURES_IN_A_ROW = 8     # failures without any new bytes before giving up
FIRST_WAIT_S, MAX_WAIT_S = 5, 300
USER_AGENT = "cfpb-semantic-layer-pipeline/1.0"  # generic on purpose: no personal details


def download(data_dir: Path = DATA_DIR, refresh: bool = False) -> Path:
    """Makes sure `data_dir`/complaints.csv exists and returns its path.

    Downloads and unzips only when the CSV is missing or `refresh` is True. Raises
    RuntimeError with a readable reason if the download keeps failing, the file arrives
    incomplete or corrupt, or the disk is too full to unzip it.
    """
    data_dir.mkdir(parents=True, exist_ok=True)
    csv_path = data_dir / CSV_NAME
    if csv_path.exists() and not refresh:
        print(f"Using the existing snapshot {csv_path} (pass --refresh to download a new one).")
        _write_snapshot_if_missing(data_dir, csv_path)
        return csv_path

    remote = _remote_info(URL)
    print(f"Downloading {URL}\n  {remote['size'] / 1e6:,.0f} MB, last modified {remote['last_modified']}")
    zip_path = data_dir / (CSV_NAME + ".zip")
    _fetch(URL, zip_path, remote)
    _unzip(zip_path, csv_path)
    _write_snapshot(data_dir, remote)
    print(f"Done: {csv_path}")
    return csv_path


def _remote_info(url: str) -> dict:
    """Size, ETag and Last-Modified of the file on the server, from a HEAD request."""
    request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
    with _with_retries("checking the file on the server", lambda: urllib.request.urlopen(request, timeout=READ_TIMEOUT_S)) as response:
        return {
            "size": int(response.headers["Content-Length"]),
            "etag": response.headers.get("ETag", ""),
            "last_modified": response.headers.get("Last-Modified", ""),
            "accepts_ranges": response.headers.get("Accept-Ranges", "") == "bytes",
        }


def _fetch(url: str, zip_path: Path, remote: dict) -> None:
    """Downloads `url` to `zip_path`, resuming a previous partial download when it is the same file.

    The partial file is `zip_path`.part, with its server ETag beside it in `.part.etag`.
    A partial file from a different version of the file (another day's export) is discarded.
    """
    part = zip_path.with_name(zip_path.name + ".part")
    etag_file = part.with_name(part.name + ".etag")
    if part.exists() and (not remote["accepts_ranges"] or not etag_file.exists() or etag_file.read_text() != remote["etag"]):
        part.unlink()  # can't safely resume: it belongs to another version, or the server can't resume
    etag_file.write_text(remote["etag"])

    failures, wait_s, last_report = 0, FIRST_WAIT_S, -1
    started, start_bytes = time.monotonic(), (part.stat().st_size if part.exists() else 0)
    while True:
        have = part.stat().st_size if part.exists() else 0
        if have >= remote["size"]:
            break
        headers = {"User-Agent": USER_AGENT}
        if have:
            # If-Range: the server sends only the missing bytes if the file is unchanged,
            # and the whole file (status 200) if it changed since we started.
            headers |= {"Range": f"bytes={have}-", "If-Range": remote["etag"]}
            print(f"  resuming at {have / 1e6:,.0f} MB")
        try:
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=READ_TIMEOUT_S) as response:
                mode = "ab" if response.status == 206 else "wb"  # 200 means start over
                with open(part, mode) as out:
                    while chunk := response.read(CHUNK_BYTES):
                        out.write(chunk)
                        failures, wait_s = 0, FIRST_WAIT_S  # progress resets the retry budget
                        done = out.tell()
                        percent = int(done * 100 / remote["size"])
                        if percent // 5 > last_report:
                            last_report = percent // 5
                            speed = (done - start_bytes) / max(time.monotonic() - started, 1e-6) / 1e6
                            print(f"  {percent:3d}%  {done / 1e6:7,.0f} MB  {speed:5.1f} MB/s")
        except (urllib.error.URLError, HTTPException, TimeoutError, ConnectionError, OSError) as error:
            failures += 1
            if failures >= MAX_FAILURES_IN_A_ROW:
                raise RuntimeError(
                    f"Download failed {failures} times in a row ({error}). Rerun the same command "
                    "to resume from where it stopped."
                ) from error
            print(f"  connection problem ({error}); retrying in {wait_s} s ({failures}/{MAX_FAILURES_IN_A_ROW})")
            time.sleep(wait_s)
            wait_s = min(wait_s * 2, MAX_WAIT_S)

    size = part.stat().st_size
    if size != remote["size"]:
        part.unlink()
        raise RuntimeError(f"Downloaded {size:,} bytes but expected {remote['size']:,}; rerun to try again.")
    part.replace(zip_path)
    etag_file.unlink(missing_ok=True)


def _unzip(zip_path: Path, csv_path: Path) -> None:
    """Extracts the CSV from `zip_path` to `csv_path`, checking the zip's CRC as it goes."""
    try:
        with zipfile.ZipFile(zip_path) as archive:
            member = next(m for m in archive.infolist() if m.filename.endswith(".csv"))
            free = shutil.disk_usage(csv_path.parent).free
            if free < member.file_size * 1.05:
                raise RuntimeError(
                    f"Not enough disk space to unzip: need {member.file_size / 1e9:.1f} GB, "
                    f"have {free / 1e9:.1f} GB free in {csv_path.parent}."
                )
            print(f"Unzipping {member.file_size / 1e9:.1f} GB to {csv_path} ...")
            tmp = csv_path.with_name(csv_path.name + ".tmp")
            with archive.open(member) as src, open(tmp, "wb") as out:
                shutil.copyfileobj(src, out, CHUNK_BYTES)  # raises BadZipFile on a CRC mismatch
            tmp.replace(csv_path)
    except (zipfile.BadZipFile, StopIteration) as error:
        zip_path.unlink(missing_ok=True)
        raise RuntimeError(f"The downloaded zip is corrupt or has no CSV ({error}); rerun with --refresh.") from error


def _write_snapshot(data_dir: Path, remote: dict) -> None:
    """Records which version of the file this is, so results can name their data snapshot."""
    try:
        snapshot_date = parsedate_to_datetime(remote["last_modified"]).date().isoformat()
    except (TypeError, ValueError):
        snapshot_date = datetime.now(timezone.utc).date().isoformat()
    info = {
        "source_url": URL,
        "snapshot_date": snapshot_date,          # the day CFPB published this export
        "server_last_modified": remote["last_modified"],
        "etag": remote["etag"],
        "zip_bytes": remote["size"],
        "downloaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    (data_dir / SNAPSHOT_NAME).write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")


def _write_snapshot_if_missing(data_dir: Path, csv_path: Path) -> None:
    """For a CSV downloaded by hand: records its file date as the snapshot date."""
    if (data_dir / SNAPSHOT_NAME).exists():
        return
    modified = datetime.fromtimestamp(csv_path.stat().st_mtime, timezone.utc)
    info = {
        "source_url": URL,
        "snapshot_date": modified.date().isoformat(),
        "note": "CSV was downloaded by hand; snapshot_date is the file's modification date.",
    }
    (data_dir / SNAPSHOT_NAME).write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")


def _with_retries(what: str, call):
    """Runs `call()` with the same wait-and-retry policy as the download itself."""
    wait_s = FIRST_WAIT_S
    for attempt in range(1, MAX_FAILURES_IN_A_ROW + 1):
        try:
            return call()
        except (urllib.error.URLError, HTTPException, TimeoutError, ConnectionError, OSError) as error:
            if attempt == MAX_FAILURES_IN_A_ROW:
                raise RuntimeError(f"Gave up {what} after {attempt} tries: {error}") from error
            print(f"  problem {what} ({error}); retrying in {wait_s} s")
            time.sleep(wait_s)
            wait_s = min(wait_s * 2, MAX_WAIT_S)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Download the CFPB complaint CSV into data/.")
    parser.add_argument("--refresh", action="store_true", help="download a new snapshot even if one exists")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR, help="where to put the files (default: data/)")
    args = parser.parse_args()
    download(args.data_dir, args.refresh)
