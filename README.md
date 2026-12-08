# localsync

`localsync` is a command-line tool for efficient, two-way data synchronization between Linux devices. It supports synchronization over an existing local Wi-Fi network (peer-to-peer) or via a physical USB drive. A key feature is its intelligent handling of SQLite database merging.

## Features

- **Multiple Sync Methods**:
    - **Network Sync (Peer-to-Peer)**: Synchronize data between two machines on the same local network. One machine acts as a "host," and the other as a "client." Uses SSH for transport.
    - **USB Sync**: Transfer data to or from a removable USB drive.
- **Intelligent Database Merging**:
    - **Two-Phase Sync**: Non-database files are synced first. Database files existing on both sides are initially skipped.
    - **Merge Strategies for SQLite**:
        - `replicate-changes`: Applies changes from one database to another using `sqldiff` and `sqlite3`. Handles common conflicts like schema mismatches and UNIQUE constraint violations for the affected database.
        - `a-wins` / `local-wins`: The local version of the database overwrites the remote/USB version.
        - `b-wins` / `usb-wins`: The remote/USB version of the database overwrites the local version.
    - **Optional Backups**: Create timestamped backups of local databases before merging or overwriting.
- **Efficient**: Uses `rsync` for file synchronization and `sqldiff` for database diffing, ensuring minimal data transfer.
- **Secure Network Sync**: Network connections are authenticated using a user-provided passphrase over SSH.

## Prerequisites

- **Python**: Version 3.7+ (may work with older 3.x, but tested with >=3.7 features like `subprocess.run` with `text=True`).
- **rsync**: Must be installed and in your system's PATH.
- **sqldiff**: Must be installed and in your system's PATH. (Usually part of SQLite command-line tools).
- **ssh**: A functional SSH client (for network sync client) and server (on the host machine for network sync) are required. `localsync host` relies on the system's SSH server.

## Installation

1.  **Get the script:**
    Download or clone `localsync.py`.

2.  **Install Python dependencies:**
    Create a `requirements.txt` file (if not already present) with the following content:
    ```
    paramiko
    zeroconf
    ```
    Then run:
    ```bash
    pip install -r requirements.txt
    ```
    (Note: `ipaddress` is used but is standard in Python 3.3+. `shutil`, `glob`, `socket`, `time`, `subprocess`, `os`, `argparse`, `sys` are standard library modules.)


3.  **Ensure `rsync` and `sqldiff` are installed.**
    On Debian/Ubuntu:
    ```bash
    sudo apt update
    sudo apt install rsync sqlite3
    ```
    On Fedora/CentOS/RHEL-derivatives:
    ```bash
    sudo dnf install rsync sqlite
    ```

4.  **Make `localsync.py` executable (optional):**
    ```bash
    chmod +x localsync.py
    ```
    You can then run it as `./localsync.py` or place it in a directory in your PATH.

## Usage

The tool is organized into subcommands. Run `localsync <command> -h` for detailed help on each command.

### Network Mode

**1. Start a Host:**
On the machine that will share a directory (e.g., "ServerBox"):
```bash
python3 localsync.py host /path/to/shared_directory -n "MySharedFiles" -p "your_secret_passphrase"
```
- `/path/to/shared_directory`: The directory you want to make available. This path will be advertised.
- `-n "MySharedFiles"`: A custom, discoverable name for this host. If omitted, defaults to the machine's hostname.
- `-p "your_secret_passphrase"`: The passphrase clients will use to connect to your system's SSH server.

The host will remain active and discoverable until you press `Ctrl+C`. Ensure your system's SSH server is running and configured to allow password authentication for the user running `localsync host`.

**2. Find Available Hosts:**
On another machine (e.g., "ClientLaptop"):
```bash
python3 localsync.py find
```
This will list available `localsync` hosts on the network, including their names, IP addresses, and the shared path they are advertising.

**3. Synchronize with a Host:**
On "ClientLaptop", to sync its `~/my_project_data` with the host named "MySharedFiles":

The client accepts only a host whose SSH key is already in `~/.ssh/known_hosts`. Before the first sync with a host, connect to it once with `ssh -p PORT user@HOST_IP` (the port and address `find` shows), check the fingerprint and accept it.

*Push local changes to the host, merging databases with remote changes applied to local, then local pushed back:*
```bash
python3 localsync.py sync MySharedFiles ~/my_project_data --push --db-merge replicate-changes --db-backup -p "your_secret_passphrase" 
```

*Pull changes from the host, making the host's database version overwrite the local one if they differ:*
```bash
python3 localsync.py sync MySharedFiles ~/my_project_data --pull --db-merge b-wins --db-backup -p "your_secret_passphrase"
```

### USB Mode

**1. Synchronize with a USB Drive:**
Ensure your USB drive is mounted (e.g., at `/media/usbX`).

*Push files from `~/local_docs` to `/media/usbX/backup_docs`, intelligently merging databases by applying USB's changes to local DB before pushing the final result:*
```bash
python3 localsync.py usb sync ~/local_docs /media/usbX/backup_docs --push --db-merge replicate-changes --db-backup
```

*Pull files from USB, making USB database versions overwrite local ones:*
```bash
python3 localsync.py usb sync ~/local_docs /media/usbX/backup_docs --pull --db-merge usb-wins --db-backup 
```

### Common Options for `sync` and `usb sync`

- `--pull`: Pull changes from remote/USB to local.
- `--push`: Push changes from local to remote/USB. (One of these is required).
- `--dry-run`: Simulate synchronization without making changes (applies to file copying operations via `rsync`). Database content modification steps via `sqldiff`/`sqlite3` are not dry-run.
- `-v, --verbose`: Enable verbose output.
- `--db-merge <strategy>`: Defines database merge strategy.
    - Network: `replicate-changes`, `a-wins` (local wins), `b-wins` (host wins).
    - USB: `replicate-changes`, `local-wins`, `usb-wins`.
    - If omitted, paired databases (existing on both sides) are not modified by rsync or merge logic.
- `--db-backup`: Create a timestamped backup of the local database before it's modified by a merge or overwritten by a "wins" strategy.

## How `replicate-changes` Works

1.  **Identify Pair**: Tool finds the same database (e.g., `data.db`) in both local and remote/USB locations.
2.  **Backup (Optional)**: If `--db-backup` is used, the local database is backed up.
3.  **Temporary Copy (Network Sync only)**: The remote database is copied to a temporary local location on the client machine.
4.  **Generate SQL Diff**: `sqldiff` compares the remote/USB database (source of changes) to the local one to find SQL statements needed to make the local database match the remote/USB one.
    ```
    # Conceptual example for what replicate-changes does:
    # sqldiff /path/to/remote_or_usb/data.db /path/to/local/data.db > changes.sql
    ```
5.  **Apply Changes**: The generated SQL (from `changes.sql`) is executed on the local database.
    ```
    # sqlite3 /path/to/local/data.db < changes.sql
    ```
6.  **Final File Sync**: A quick `rsync` updates the remote/USB database with the merged local version.
7.  **Cleanup**: Temporary files (diff script, downloaded remote DB for network sync) are removed.

**Conflict Handling for `replicate-changes`**:
- **Primary Key Conflicts**: If `sqlite3` reports a "UNIQUE constraint failed" error (or similar) during the application of the SQL diff, the merge for that specific database is halted.
- **Schema Mismatches**: If `sqldiff` reports schema differences (often by outputting an error message directly into the diff file), the merge for that database is halted.
In these cases, the original local file, any local backup created, and the remote/USB file are left as they were for manual inspection and resolution. The local file might be partially modified if a transaction within the SQL diff failed midway, though `sqldiff --transaction` aims to prevent this.

## Future Considerations (Not Implemented)

- Direct Bluetooth synchronization method.
- More advanced SSH security options for the client (e.g., specific key files).
- `localsync host` running its own embedded SSH server via Paramiko (instead of relying on system SSHD), which could allow more integrated passphrase handling for the host itself.
- Formal packaging as a distributable Python package (e.g., via PyPI using `setup.py` or `pyproject.toml`).
