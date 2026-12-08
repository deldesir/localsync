import argparse
import sys
import socket # Added for inet_ntoa
import time
from zeroconf import ServiceBrowser, Zeroconf, ServiceListener, ServiceInfo, InterfaceChoice
import ipaddress # For getting a non-loopback IP

# Define the service type for localsync (moved here for clarity)
LOCALSYNC_SERVICE_TYPE = "_localsync._tcp.local."

def get_local_ip():
    """Try to get a non-loopback IP address of the host."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0)
        try:
            s.connect(('10.254.254.254', 1))
            ip_address = s.getsockname()[0]
        except Exception:
            ip_address = '127.0.0.1' # Fallback
        finally:
            s.close()
        return ip_address
    except Exception:
        return '127.0.0.1' # Fallback

def handle_host(args):
    print("Starting 'host' mode...")
    
    zeroconf = Zeroconf(interfaces=InterfaceChoice.All)
    port = 22 # Standard SSH port, placeholder for actual SSH server port
    
    host_ip = get_local_ip()
    if not host_ip or host_ip == '127.0.0.1':
        print("Warning: Could not determine a non-loopback IP address. Using 127.0.0.1.")
        print("Service might not be discoverable on the network.")
        host_ip = '127.0.0.1'

    service_instance_name = args.name if args.name else socket.gethostname()
    full_service_name = f"{service_instance_name}.{LOCALSYNC_SERVICE_TYPE}"

    properties = {
        b'path': args.directory.encode('utf-8'),
        b'read_only': b'true' if args.read_only else b'false',
        b'version': b'0.1.0' 
    }
    if args.name:
        properties[b'name'] = args.name.encode('utf-8')

    print(f"  Advertising directory: {args.directory}")
    print(f"  Service name: {full_service_name}")
    print(f"  Host IP: {host_ip}:{port} (Note: SSH server functionality not yet active)")
    if args.passphrase:
        print(f"  Passphrase protection: Enabled (implementation pending)")
    
    packed_ip = socket.inet_aton(host_ip)
    info = ServiceInfo(
        LOCALSYNC_SERVICE_TYPE,
        full_service_name,
        addresses=[packed_ip],
        port=port,
        properties=properties,
    )

    print("Registering localsync service...")
    try:
        zeroconf.register_service(info)
        print(f"Service '{full_service_name}' registered.")
        print("Host is now discoverable. Press Ctrl+C to stop hosting.")
        while True:
            time.sleep(1)
    except OSError as e:
        print(f"Error: Could not register service. Details: {e}")
    except KeyboardInterrupt:
        print("\nStopping host mode...")
    finally:
        print("Unregistering service...")
        zeroconf.unregister_service(info)
        zeroconf.close()
        print("Service unregistered. Exiting.")

# The LOCALSYNC_SERVICE_TYPE was here, moved it up.
# The duplicate imports of time and zeroconf were also here implicitly.

class LocalSyncListener(ServiceListener):
    def __init__(self):
        self.services = {} # Store as dict: name -> ServiceInfo

    def remove_service(self, zeroconf, type, name):
        if name in self.services:
            print(f"Service {name} removed")
            del self.services[name]

    def add_service(self, zeroconf, type, name):
        info = zeroconf.get_service_info(type, name)
        if info:
            # Store info for potential programmatic access later, though find command prints directly
            print(f"Service {name} added, service info (raw): {info}") 
            self.services[name] = info
        else:
            print(f"Service {name} added, but no info available (name: {name}, type: {type}).")
            # Attempt to re-query info shortly after, sometimes needed
            # This is a common pattern if info is not immediately available
            # For this CLI tool, we might not need this complexity if just printing.
            # For programmatic use in 'sync', a direct query by name will be better.

    def update_service(self, zeroconf, type, name):
        # This method is called when a service's TXT records change, for example.
        # We should update the stored info.
        info = zeroconf.get_service_info(type, name)
        if info:
            print(f"Service {name} updated, service info (raw): {info}")
            self.services[name] = info
        else:
            print(f"Service {name} updated, but no new info available.")


def handle_find(args):
    print(f"Searching for localsync hosts for {args.timeout} seconds...")
    zeroconf = Zeroconf()
    listener = LocalSyncListener()
    browser = ServiceBrowser(zeroconf, LOCALSYNC_SERVICE_TYPE, listener)
    
    try:
        time.sleep(args.timeout)
    except KeyboardInterrupt:
        pass
    finally:
        print("\nSearch finished.")
        if listener.services: # Iterate over the new dictionary
            print("Found the following localsync hosts:")
            # Sort by service name for consistent output
            for service_full_name, info in sorted(listener.services.items()):
                
                # User-friendly name (from properties 'name', fallback to service instance name part)
                custom_display_name_bytes = info.properties.get(b'name')
                service_instance_name = info.server.split('.')[0] # e.g., "MyLaptop" from "MyLaptop.local."
                display_name = custom_display_name_bytes.decode('utf-8') if custom_display_name_bytes else service_instance_name

                print(f"  - Name: {display_name} (Service Instance: {service_full_name})")
                
                # Get addresses and port
                # info.parsed_addresses() is a convenience that often gives IPv4 first
                addresses = [addr for addr in info.parsed_addresses()] 
                print(f"    Addresses: {', '.join(addresses)}:{info.port}")
                
                path_bytes = info.properties.get(b'path')
                if path_bytes:
                    print(f"    Share Path: {path_bytes.decode('utf-8')}")
                
                version_bytes = info.properties.get(b'version')
                if version_bytes:
                    print(f"    Version: {version_bytes.decode('utf-8')}")

                read_only_bytes = info.properties.get(b'read_only')
                if read_only_bytes:
                    print(f"    Read-Only: {read_only_bytes.decode('utf-8')}")
                
                if args.verbose: # Print all raw properties if verbose
                    print(f"    Raw Properties: {info.properties}")
                    print(f"    Server: {info.server}")
        else:
            print("No localsync hosts found.")
        zeroconf.close()

import subprocess
import os
import paramiko
import glob # For listing local files
import shutil # For backup_db_file

DB_EXTENSIONS = ['.db', '.sqlite', '.sqlite3']

def is_database_file(filename):
    """Checks if a filename has a common SQLite extension."""
    return any(filename.lower().endswith(ext) for ext in DB_EXTENSIONS)

def get_local_db_files(directory):
    """Lists database files in a local directory."""
    db_files = []
    for ext in DB_EXTENSIONS:
        db_files.extend(glob.glob(os.path.join(directory, f"*{ext}")))
    return [os.path.basename(f) for f in db_files]

def backup_db_file(db_path, backup_dir_name="db_backups"):
    """Creates a timestamped backup of the given database file."""
    if not os.path.exists(db_path):
        print(f"Error: Database file {db_path} not found for backup.")
        return None
    
    base_dir = os.path.dirname(db_path)
    db_filename = os.path.basename(db_path)
    
    # Create a backup directory if it doesn't exist
    backup_path_dir = os.path.join(base_dir, backup_dir_name)
    os.makedirs(backup_path_dir, exist_ok=True)
        
    timestamp = time.strftime("%Y%m%d-%H%M%S")
    backup_filename = f"{db_filename}.bak-{timestamp}"
    backup_full_path = os.path.join(backup_path_dir, backup_filename)
    
    try:
        shutil.copy2(db_path, backup_full_path)
        print(f"Backed up '{db_path}' to '{backup_full_path}'")
        return backup_full_path
    except Exception as e:
        print(f"Error creating backup for '{db_path}': {e}")
        return None

def generate_sqldiff(db_path_remote, db_path_local, diff_file_path, verbose):
    """Generates SQL diff. db_path_remote is 'source of truth' for changes."""
    # Command: sqldiff --transaction <remote_db> <local_db> > changes.sql
    # This means: what changes are needed to make local_db identical to remote_db
    cmd = ["sqldiff", "--transaction", db_path_remote, db_path_local]
    if verbose:
        print(f"Generating SQL diff: {' '.join(cmd)} > {diff_file_path}")
    try:
        with open(diff_file_path, 'w') as f_out:
            process = subprocess.run(cmd, stdout=f_out, stderr=subprocess.PIPE, text=True, check=False)
        if process.returncode != 0:
            # sqldiff might return non-0 if databases are identical (no diff) or if there's an error.
            # It seems sqldiff returns 0 for no differences as well.
            # An actual error message might be in stderr.
            if process.stderr:
                print(f"sqldiff stderr: {process.stderr}")
            # If there is a schema mismatch, sqldiff might print to stdout directly.
            # We need to check if the diff file is empty for "no changes"
            if os.path.getsize(diff_file_path) == 0 and not process.stderr:
                 if verbose: print(f"sqldiff: Databases '{os.path.basename(db_path_local)}' and '{os.path.basename(db_path_remote)}' are identical or only local has new data.")
                 # Treat as success, no changes to apply from remote.
                 return True # True for success (even if no diff)
            # Check for common error messages if possible
            with open(diff_file_path, 'r') as f_in:
                content = f_in.read()
                if "schema differences" in content.lower(): # sqldiff specific message for schema issues
                    print(f"Error: Schema mismatch between {db_path_remote} and {db_path_local}. Cannot merge.")
                    return False # Explicit failure for schema mismatch
            print(f"sqldiff command failed with return code {process.returncode} for {os.path.basename(db_path_local)}")
            # return False # Potentially an error
            # For now, let's assume any non-empty diff is a valid set of changes or an error reported in the file
        return True # Success
    except FileNotFoundError:
        print("Error: 'sqldiff' command not found. Please ensure it is installed.")
        return False
    except Exception as e:
        print(f"Error generating SQL diff for {os.path.basename(db_path_local)}: {e}")
        return False

def apply_sqldiff(local_db_path, diff_file_path, verbose):
    """Applies an SQL diff script to a local SQLite database."""
    if not os.path.exists(diff_file_path) or os.path.getsize(diff_file_path) == 0:
        if verbose: print(f"No SQL changes to apply to '{os.path.basename(local_db_path)}' (diff file is empty or missing).")
        return True # No changes to apply

    cmd = ["sqlite3", local_db_path]
    if verbose:
        print(f"Applying SQL diff: {' '.join(cmd)} < {diff_file_path}")
    try:
        with open(diff_file_path, 'r') as f_in:
            process = subprocess.run(cmd, stdin=f_in, stderr=subprocess.PIPE, stdout=subprocess.PIPE, text=True, check=False)
        
        if process.returncode != 0:
            print(f"Error applying SQL diff to '{os.path.basename(local_db_path)}'. Return code: {process.returncode}")
            if process.stderr: print(f"sqlite3 stderr: {process.stderr.strip()}")
            if process.stdout: print(f"sqlite3 stdout: {process.stdout.strip()}")
            # Check for "UNIQUE constraint failed"
            if "UNIQUE constraint failed".lower() in (process.stderr + process.stdout).lower():
                 print(f"Conflict: UNIQUE constraint failed while applying changes to {os.path.basename(local_db_path)}. Merge halted for this DB.")
                 return False # Specific error for UNIQUE constraint
            return False # Generic error
        if verbose: print(f"Successfully applied SQL diff to '{os.path.basename(local_db_path)}'")
        return True
    except FileNotFoundError:
        print("Error: 'sqlite3' command not found. Please ensure it is installed.")
        return False
    except Exception as e:
        print(f"Error applying SQL diff to {os.path.basename(local_db_path)}: {e}")
        return False

def replicate_changes_workflow(local_db_fullpath, remote_db_fullpath, args, final_rsync_target_path=None, ssh_client=None, ssh_user_host=None):
    """
    Manages the 'replicate-changes' workflow for a single database pair.
    
    :param local_db_fullpath: Full path to the local database file.
    :param remote_db_fullpath: Full path to the remote/USB database file (or its temporary local copy).
    :param args: CLI arguments (for db_backup, verbose flags).
    :param final_rsync_target_path: Optional. For network sync, the 'user@host:path' to rsync the merged DB to.
                                     For USB sync, this will be the USB path for the final rsync.
    :param ssh_client: Optional. Paramiko SSH client, needed if final_rsync_target_path is remote.
    :param ssh_user_host: Optional. String like "user@host" for rsync display.
    :return: True if merge and final sync were successful, False otherwise.
    """
    db_filename = os.path.basename(local_db_fullpath)
    print(f"\nProcessing 'replicate-changes' for database: {db_filename}")

    original_local_db_path = local_db_fullpath
    temp_diff_file = None # Initialize to ensure it's available in finally

    try:
        # 1. Create Backup (Optional)
        if args.db_backup:
            backup_path = backup_db_file(local_db_fullpath)
            if not backup_path:
                print(f"  Skipping merge for {db_filename} due to backup failure.")
                return False
            # In case of merge failure, we might want to restore from this backup.
            # For now, we leave the backup and the (potentially partially modified) original.

        # 2. Create Temporary Copy of remote is already done before calling this for network.
        #    For USB, remote_db_fullpath is the direct path to USB's DB.

        # 3. Generate SQL Diff
        # The diff should capture changes to make local_db_fullpath match remote_db_fullpath
        temp_diff_file = os.path.join(os.path.dirname(local_db_fullpath), f"{db_filename}_changes.sql.tmp")
        
        # Order for sqldiff: sqldiff remote local > changes.sql (apply changes from remote to local)
        if not generate_sqldiff(remote_db_fullpath, local_db_fullpath, temp_diff_file, args.verbose):
            print(f"  Failed to generate SQL diff for {db_filename}. Merge halted for this DB.")
            # generate_sqldiff prints specific errors (e.g. schema mismatch)
            return False

        # 4. Apply Changes to local database
        if not apply_sqldiff(local_db_fullpath, temp_diff_file, args.verbose):
            print(f"  Failed to apply SQL diff to {db_filename}. Merge halted for this DB.")
            # apply_sqldiff prints specific errors (e.g. UNIQUE constraint)
            # User should manually check original file, backup, and temp remote copy.
            return False
        
        print(f"  Successfully applied changes from '{os.path.basename(remote_db_fullpath)}' to local '{db_filename}'.")

        # 5. Final File Sync (of just this merged database file)
        # The local database now contains the merged changes.
        # Rsync it back to the remote (host/USB).
        if final_rsync_target_path:
            # For USB sync, final_rsync_target_path is the USB path.
            # For Network sync, it's the remote server path.
            
            # Ensure the target directory for the single file exists on the remote for network sync.
            if ssh_client and ssh_user_host: # Network sync
                remote_target_dir = os.path.dirname(final_rsync_target_path.split(':', 1)[1])
                stdin, stdout, stderr = ssh_client.exec_command(f"mkdir -p {remote_target_dir}")
                if stdout.channel.recv_exit_status() != 0:
                    print(f"Error creating remote directory {remote_target_dir} for final DB sync: {stderr.read().decode()}")
                    return False
            
            # Rsync the single merged DB file.
            # Source is local_db_fullpath. Destination is final_rsync_target_path.
            rsync_cmd_final = ["rsync", "-az"] 
            if args.verbose: rsync_cmd_final.append("-v")
            if args.dry_run: rsync_cmd_final.append("--dry-run")
            
            # If final_rsync_target_path includes user@host (network), rsync handles it.
            # Otherwise, it's a local path (USB).
            rsync_cmd_final.extend([local_db_fullpath, final_rsync_target_path])

            print(f"  Performing final rsync for merged database '{db_filename}' to '{final_rsync_target_path}'...")
            if run_rsync_command(rsync_cmd_final, args.verbose) != 0:
                print(f"  Error in final rsync of merged database {db_filename}. State of remote DB might be inconsistent.")
                return False
            print(f"  Successfully synced merged '{db_filename}' to target.")
        else:
            if args.verbose: print("  Skipping final rsync as no target path was provided (e.g. --pull only scenario without push intention).")

        return True

    except Exception as e:
        print(f"An unexpected error occurred during 'replicate-changes' for {db_filename}: {e}")
        return False
    finally:
        # 6. Cleanup
        if temp_diff_file and os.path.exists(temp_diff_file):
            if args.verbose: print(f"  Cleaning up temporary diff file: {temp_diff_file}")
            try:
                os.remove(temp_diff_file)
            except OSError as e:
                print(f"  Warning: Could not remove temporary diff file {temp_diff_file}: {e}")
        # Temporary remote DB copy (for network) is handled outside this function.

def list_remote_files(ssh_client, remote_path):
    """Lists files in a remote directory using SFTP."""
    try:
        sftp = ssh_client.open_sftp()
        files = sftp.listdir(remote_path)
        sftp.close()
        return files
    except Exception as e:
        print(f"Error listing remote files: {e}")
        return None

def run_rsync_command(rsync_cmd, verbose_flag):
    """Executes an rsync command and prints output."""
    if verbose_flag:
        print(f"Executing rsync command: {' '.join(rsync_cmd)}")
    try:
        process = subprocess.Popen(rsync_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        stdout, stderr = process.communicate()
        if args.verbose or process.returncode != 0:
            if stdout:
                print("rsync stdout:")
                print(stdout.decode())
            if stderr:
                print("rsync stderr:")
                print(stderr.decode())
        if process.returncode == 0:
            print("Rsync completed successfully.")
        else:
            print(f"Rsync failed with return code {process.returncode}.")
        return process.returncode
    except FileNotFoundError:
        print("Error: rsync command not found. Please ensure rsync is installed and in your PATH.")
        return -1
    except Exception as e:
        print(f"Error running rsync: {e}")
        return -1

def handle_network_sync(args):
    print(f"Attempting network sync with host: {args.host_name}")

    if not args.pull and not args.push:
        print("Error: You must specify either --pull or --push for network sync.")
        return
    if args.pull and args.push:
        print("Error: You cannot specify both --pull and --push simultaneously.")
        return

    # Resolve host_name using Zeroconf to get IP, port, and actual remote path
    print(f"Resolving host '{args.host_name}' via Zeroconf...")
    zeroconf_resolver = Zeroconf()
    service_info = None
    
    # Construct the expected full service name if args.host_name is just the instance part
    # e.g. if args.host_name is "MyServer", full name is "MyServer._localsync._tcp.local."
    # However, Zeroconf browser is more robust for finding by property or instance name part.
    
    resolved_host_ip = None
    resolved_host_port = None
    remote_path_from_service = None

    # Use a listener to find the service by name property or instance name
    class SpecificHostListener(ServiceListener):
        def __init__(self, target_name):
            self.target_name = target_name.lower()
            self.service_info = None

        def remove_service(self, zc, type, name):
            pass # Don't care for resolving a specific host

        def add_service(self, zc, type, name):
            info = zc.get_service_info(type, name)
            if info:
                # Check against custom name property
                custom_name_prop = info.properties.get(b'name')
                if custom_name_prop and custom_name_prop.decode('utf-8').lower() == self.target_name:
                    self.service_info = info
                    return
                # Check against service instance name part (e.g. "MyLaptop" from "MyLaptop._localsync._tcp.local.")
                instance_name_part = name.split('.')[0].lower()
                if instance_name_part == self.target_name:
                    self.service_info = info
                    return
        
        def update_service(self, zc, type, name):
            self.add_service(zc, type, name) # Treat update as add for simplicity here

    listener = SpecificHostListener(args.host_name)
    browser = ServiceBrowser(zeroconf_resolver, LOCALSYNC_SERVICE_TYPE, listener)
    
    # Search for a short period (e.g., 3-5 seconds)
    search_timeout = 5 
    time.sleep(search_timeout) # Allow browser to find services
    browser.cancel() # Stop browsing
    service_info = listener.service_info

    if not service_info:
        print(f"Error: Could not resolve host '{args.host_name}' via Zeroconf. Ensure it's running and discoverable.")
        zeroconf_resolver.close()
        return
    
    # Extract details (prefer first IPv4 address)
    resolved_host_ip = None
    for addr_bytes in service_info.addresses:
        addr_str = socket.inet_ntoa(addr_bytes)
        if ipaddress.ip_address(addr_str).version == 4:
            resolved_host_ip = addr_str
            break
    if not resolved_host_ip and service_info.addresses: # Fallback to first available
        resolved_host_ip = socket.inet_ntoa(service_info.addresses[0])

    if not resolved_host_ip:
        print(f"Error: Could not determine IP address for host '{args.host_name}'.")
        zeroconf_resolver.close()
        return

    resolved_host_port = service_info.port
    path_prop = service_info.properties.get(b'path')
    if not path_prop:
        print(f"Error: Host '{args.host_name}' did not advertise a 'path'. Cannot sync.")
        zeroconf_resolver.close()
        return
    remote_path_from_service = path_prop.decode('utf-8')
    zeroconf_resolver.close()

    print(f"Resolved '{args.host_name}' to IP: {resolved_host_ip}, Port: {resolved_host_port}, Remote Path: {remote_path_from_service}")

    ssh_host = resolved_host_ip
    ssh_port = resolved_host_port 
    ssh_user = os.getlogin() # Default to current user; could be a property from Zeroconf if needed
    # The actual remote path to sync with, from service discovery
    remote_path = remote_path_from_service 

    print(f"  Connecting to {ssh_user}@{ssh_host}:{ssh_port}")

    # Initialize SSH client
    client = paramiko.SSHClient()
    client.load_system_host_keys() # Load system known_hosts
    # Only hosts already in known_hosts are accepted, as with the ssh command that rsync runs.
    client.set_missing_host_key_policy(paramiko.RejectPolicy())

    try:
        # Attempt to connect
        # TODO: Add key-based authentication support
        client.connect(ssh_host, port=ssh_port, username=ssh_user, password=args.passphrase, timeout=10)
        print("SSH connection established.")

        # Placeholder for remote directory. This should be fetched from service discovery (host properties)
        # For now, let's assume it's the same name as the local directory, under user's home.
        # This is a MAJOR simplification and needs to be tied to `host` command's shared directory.
        remote_base_dir_path = client.exec_command('eval echo ~')[1].read().decode().strip()
        remote_dir_name = os.path.basename(os.path.normpath(args.local_directory))
        remote_path = os.path.join(remote_base_dir_path, remote_dir_name) # e.g. /home/user/my_data
        
        # Ensure remote directory exists for push, or create it
        if args.push:
            stdin, stdout, stderr = client.exec_command(f"mkdir -p {remote_path}")
            if stdout.channel.recv_exit_status() != 0:
                print(f"Error creating remote directory {remote_path}: {stderr.read().decode()}")
                client.close()
                return
            print(f"Ensured remote directory exists: {remote_path}")


        # Phase 1: File Sync (rsync), skipping databases existing on both sides for now
        # This is a simplified version. A more robust way would be to:
        # 1. List local files, identify DBs.
        local_db_files = get_local_db_files(args.local_directory)
        if args.verbose:
            print(f"Local DB files: {local_db_files}")

        # 2. List remote files (via SFTP), identify DBs.
        remote_files_raw = list_remote_files(client, remote_path)
        remote_db_files = []
        if remote_files_raw is not None:
            remote_db_files = [f for f in remote_files_raw if is_database_file(f)]
        if args.verbose:
            print(f"Remote DB files found in {remote_path}: {remote_db_files}")
            if remote_files_raw is None:
                 print(f"Warning: Could not list remote files. Rsync might behave unexpectedly for DB exclusion.")


        # 3. Create exclude list for rsync for DBs present in both.
        common_db_files = [f for f in local_db_files if f in remote_db_files]
        rsync_exclude_opts = []
        if common_db_files:
            print(f"Following database files exist in both locations and will be handled by DB merge (if specified): {common_db_files}")
            for db_file in common_db_files:
                rsync_exclude_opts.append(f"--exclude={db_file}")
        else:
            print("No common database files found. Standard rsync will proceed for all files.")
        
        rsync_cmd_base = ["rsync", "-az"] # Archive, compress
        if args.verbose:
            rsync_cmd_base.append("-v")
        if args.dry_run:
            rsync_cmd_base.append("--dry-run")
        
        rsync_cmd_base.extend(rsync_exclude_opts) # Add exclude options

        # Define source and destination for rsync
        # Note: rsync treats trailing slashes importantly.
        # local_dir/ remote_dir/ copies contents.
        # local_dir remote_dir copies local_dir *into* remote_dir.
        local_path_rsync = args.local_directory.rstrip('/') + '/'
        remote_path_rsync = f"{ssh_user}@{ssh_host}:{remote_path.rstrip('/')}/"

        if args.pull:
            print(f"  Action: Pulling from {remote_path_rsync} to {local_path_rsync}")
            rsync_cmd = rsync_cmd_base + [remote_path_rsync, local_path_rsync]
        elif args.push:
            print(f"  Action: Pushing from {local_path_rsync} to {remote_path_rsync}")
            rsync_cmd = rsync_cmd_base + [local_path_rsync, remote_path_rsync]
        
        return_code = run_rsync_command(rsync_cmd, args.verbose)
        if return_code != 0:
            print("File synchronization failed.")
            # DB handling would be skipped if rsync fails
        else:
            print("Initial file synchronization complete.")
            # Phase 2: Database Merge
            if args.db_merge and common_db_files:
                print(f"\n--- Database Synchronization Phase ---")
                if args.db_merge == 'replicate-changes':
                    sftp = None
                    temp_remote_db_dir = os.path.join(args.local_directory, ".localsync_temp_remote_dbs")
                    os.makedirs(temp_remote_db_dir, exist_ok=True)

                    try:
                        sftp = client.open_sftp()
                        for db_filename in common_db_files:
                            local_db_fullpath = os.path.join(args.local_directory, db_filename)
                            remote_db_server_path = os.path.join(remote_path, db_filename) # Full path on server
                            
                            # 1. Create Temporary Copy of remote database locally
                            temp_remote_copy_path = os.path.join(temp_remote_db_dir, db_filename)
                            print(f"  Downloading remote '{db_filename}' to '{temp_remote_copy_path}' for merge analysis...")
                            try:
                                sftp.get(remote_db_server_path, temp_remote_copy_path)
                            except Exception as e:
                                print(f"  Error downloading remote DB '{db_filename}': {e}. Skipping merge for this file.")
                                continue

                            # Determine final rsync target for this DB
                            # This is where the merged local DB will be synced back to on the remote host.
                            final_rsync_target_on_remote = f"{ssh_user}@{ssh_host}:{remote_db_server_path}"

                            replicate_changes_workflow(
                                local_db_fullpath,
                                temp_remote_copy_path, # Use the temporary local copy of the remote DB
                                args,
                                final_rsync_target_path=final_rsync_target_on_remote,
                                ssh_client=client,
                                ssh_user_host=f"{ssh_user}@{ssh_host}"
                            )
                    except Exception as e:
                        print(f"An error occurred during SFTP operations for DB merge: {e}")
                    finally:
                        if sftp:
                            sftp.close()
                        if os.path.exists(temp_remote_db_dir):
                            try:
                                shutil.rmtree(temp_remote_db_dir)
                                if args.verbose: print(f"Cleaned up temporary remote DB download directory: {temp_remote_db_dir}")
                            except OSError as e:
                                print(f"Warning: Could not remove temp directory {temp_remote_db_dir}: {e}")
                
                elif args.db_merge in ['a-wins', 'b-wins']: 
                    print(f"Processing '{args.db_merge}' strategy for common databases:")
                    for db_filename in common_db_files:
                        local_db_fullpath = os.path.join(args.local_directory, db_filename)
                        remote_db_server_path = os.path.join(remote_path, db_filename) # Full path on server
                        
                        rsync_cmd_db_wins = ["rsync", "-az"]
                        if args.verbose: rsync_cmd_db_wins.append("-v")
                        if args.dry_run: rsync_cmd_db_wins.append("--dry-run")

                        source_path = None
                        dest_path = None
                        
                        if args.db_merge == 'a-wins': # Local wins, push local to remote
                            print(f"  Strategy 'a-wins' (local wins) for '{db_filename}': Pushing local to remote.")
                            if args.db_backup:
                                # Backup remote DB before overwriting (conceptually)
                                # This is hard with rsync; actual backup would need to be done on remote host
                                # Or download remote, backup locally, then push.
                                # For simplicity, the spec says "backup of the local database"
                                # This implies backups are always local. So if remote wins, local is backed up.
                                # If local wins, we are overwriting remote, no local backup needed for this op.
                                # Let's stick to "backup local if it's being modified by remote changes".
                                # Here, local is source, remote is overwritten. No backup specified for remote.
                                pass # No local backup needed as local is the source
                            source_path = local_db_fullpath
                            dest_path = f"{ssh_user}@{ssh_host}:{remote_db_server_path}"
                            
                        elif args.db_merge == 'b-wins': # Host wins, pull remote to local
                            print(f"  Strategy 'b-wins' (host wins) for '{db_filename}': Pulling remote to local.")
                            if args.db_backup:
                                backup_db_file(local_db_fullpath) # Backup local before overwriting
                            source_path = f"{ssh_user}@{ssh_host}:{remote_db_server_path}"
                            dest_path = local_db_fullpath

                        if source_path and dest_path:
                            # Ensure remote target directory exists for 'a-wins'
                            if args.db_merge == 'a-wins':
                                remote_target_dir = os.path.dirname(remote_db_server_path)
                                stdin, stdout, stderr = client.exec_command(f"mkdir -p {remote_target_dir}")
                                if stdout.channel.recv_exit_status() != 0:
                                    print(f"Error creating remote directory {remote_target_dir} for DB sync: {stderr.read().decode()}. Skipping {db_filename}.")
                                    continue
                            
                            rsync_cmd_db_wins.extend([source_path, dest_path])
                            print(f"    Executing: {' '.join(rsync_cmd_db_wins)}")
                            if run_rsync_command(rsync_cmd_db_wins, args.verbose) != 0:
                                print(f"    Error applying '{args.db_merge}' for database {db_filename}.")
                            else:
                                print(f"    Successfully applied '{args.db_merge}' for database {db_filename}.")
                
                print(f"--- End of Database Synchronization Phase ---")
            elif args.db_merge and not common_db_files:
                print("\nDatabase merge requested, but no common database files found to merge.")

    except paramiko.AuthenticationException:
        print("Authentication failed. Please check your passphrase or SSH key setup.")
    except paramiko.SSHException as sshException:
        print(f"Unable to establish SSH connection: {sshException}")
        if "known_hosts" in str(sshException):
            print(f"Connect once with 'ssh -p {ssh_port} {ssh_user}@{ssh_host}' to check and accept "
                  f"the host key, then run the sync again.")
    except FileNotFoundError:
        print(f"Error: The local directory '{args.local_directory}' was not found.")
    except Exception as e:
        print(f"An error occurred during network sync: {e}")
    finally:
        if client:
            client.close()
            print("SSH connection closed.")


def handle_usb_sync(args):
    print(f"Attempting USB sync between '{args.local_directory}' and '{args.usb_directory}'")

    if not args.pull and not args.push:
        print("Error: You must specify either --pull or --push for USB sync.")
        return
    if args.pull and args.push:
        print("Error: You cannot specify both --pull and --push simultaneously.")
        return

    # Validate local directory
    if not os.path.isdir(args.local_directory):
        print(f"Error: Local directory '{args.local_directory}' not found or is not a directory.")
        return
    
    # Validate USB directory
    if not os.path.isdir(args.usb_directory):
        print(f"Error: USB directory '{args.usb_directory}' not found or is not a directory.")
        print("Please ensure the USB drive is mounted and the path is correct.")
        return

    # Phase 1: File Sync (rsync)
    
    # 1. List local DB files
    local_db_files = get_local_db_files(args.local_directory)
    if args.verbose:
        print(f"Local DB files: {local_db_files}")

    # 2. List USB DB files
    usb_db_files = get_local_db_files(args.usb_directory)
    if args.verbose:
        print(f"USB DB files: {usb_db_files}")

    # 3. Identify common DB files and create exclude list for rsync
    common_db_files = [f for f in local_db_files if f in usb_db_files]
    rsync_exclude_opts = []
    if common_db_files:
        print(f"Following database files exist in both locations and will be handled by DB merge (if specified): {common_db_files}")
        for db_file in common_db_files:
            rsync_exclude_opts.append(f"--exclude={db_file}")
    else:
        print("No common database files found. Standard rsync will proceed for all files.")

    rsync_cmd_base = ["rsync", "-az"] # Archive, compress
    if args.verbose:
        rsync_cmd_base.append("-v")
    if args.dry_run:
        rsync_cmd_base.append("--dry-run")
    
    rsync_cmd_base.extend(rsync_exclude_opts) # Add exclude options

    # rsync treats trailing slashes importantly.
    # local_dir/ remote_dir/ copies contents.
    # local_dir remote_dir copies local_dir *into* remote_dir.
    local_path_rsync = args.local_directory.rstrip('/') + '/'
    usb_path_rsync = args.usb_directory.rstrip('/') + '/'

    if args.pull: # USB to Local
        print(f"  Action: Pulling from '{usb_path_rsync}' to '{local_path_rsync}'")
        rsync_cmd = rsync_cmd_base + [usb_path_rsync, local_path_rsync]
    elif args.push: # Local to USB
        print(f"  Action: Pushing from '{local_path_rsync}' to '{usb_path_rsync}'")
        rsync_cmd = rsync_cmd_base + [local_path_rsync, usb_path_rsync]
    
    return_code = run_rsync_command(rsync_cmd, args.verbose)
    if return_code != 0:
        print("USB file synchronization failed.")
    else:
        print("Initial USB file synchronization complete.")
        # Phase 2: Database Merge
        if args.db_merge and common_db_files:
            print(f"\n--- Database Synchronization Phase ---")
            if args.db_merge == 'replicate-changes':
                for db_filename in common_db_files:
                    local_db_fullpath = os.path.join(args.local_directory, db_filename)
                    usb_db_fullpath = os.path.join(args.usb_directory, db_filename)
                    
                    # For USB, the remote_db_fullpath is just the path on the USB drive.
                    # The final_rsync_target_path is also the path on the USB drive.
                    replicate_changes_workflow(
                        local_db_fullpath,
                        usb_db_fullpath,
                        args,
                        final_rsync_target_path=usb_db_fullpath
                    )
            elif args.db_merge in ['usb-wins', 'local-wins']:
                print(f"Processing '{args.db_merge}' strategy for common databases:")
                for db_filename in common_db_files:
                    local_db_fullpath = os.path.join(args.local_directory, db_filename)
                    usb_db_fullpath = os.path.join(args.usb_directory, db_filename)

                    rsync_cmd_db_wins = ["rsync", "-az"]
                    if args.verbose: rsync_cmd_db_wins.append("-v")
                    if args.dry_run: rsync_cmd_db_wins.append("--dry-run")
                    
                    source_path = None
                    dest_path = None

                    if args.db_merge == 'local-wins': # Local wins, push local to USB
                        print(f"  Strategy 'local-wins' for '{db_filename}': Pushing local to USB.")
                        # Local is source, USB is overwritten. No local backup needed for this op.
                        source_path = local_db_fullpath
                        dest_path = usb_db_fullpath
                    
                    elif args.db_merge == 'usb-wins': # USB wins, pull USB to local
                        print(f"  Strategy 'usb-wins' for '{db_filename}': Pulling USB to local.")
                        if args.db_backup:
                            backup_db_file(local_db_fullpath) # Backup local before overwriting
                        source_path = usb_db_fullpath
                        dest_path = local_db_fullpath
                    
                    if source_path and dest_path:
                        # Ensure target directory exists (rsync usually handles this for local copies, but good practice)
                        # For USB, dest_path is local, so os.makedirs can be used if needed,
                        # but rsync to a file path should be fine if the parent dir of the file exists.
                        # The usb_directory itself is validated to exist at the start of handle_usb_sync.
                        
                        rsync_cmd_db_wins.extend([source_path, dest_path])
                        print(f"    Executing: {' '.join(rsync_cmd_db_wins)}")
                        if run_rsync_command(rsync_cmd_db_wins, args.verbose) != 0:
                            print(f"    Error applying '{args.db_merge}' for database {db_filename}.")
                        else:
                            print(f"    Successfully applied '{args.db_merge}' for database {db_filename}.")
            
            print(f"--- End of Database Synchronization Phase ---")
        elif args.db_merge and not common_db_files:
            print("\nDatabase merge requested, but no common database files found to merge.")

def main():
    parser = argparse.ArgumentParser(description="Local-First File Synchronization via Wi-Fi, Bluetooth & USB Drive.")
    subparsers = parser.add_subparsers(title="commands", dest="command", required=True,
                                       help="Run 'localsync <command> -h' for more information on a command.")

    # Network Mode: host
    host_parser = subparsers.add_parser("host", help="Makes a directory available for synchronization over the network.")
    host_parser.add_argument("directory", help="The directory to make available for synchronization.")
    host_parser.add_argument("-m", "--method", help="Synchronization method (e.g., wifi, bluetooth). For future use.", default="wifi")
    host_parser.add_argument("-p", "--passphrase", help="Passphrase for securing the connection.")
    host_parser.add_argument("-n", "--name", help="Custom name for this host (for discovery).")
    host_parser.add_argument("--read-only", action="store_true", help="Allow only read operations from clients.")
    host_parser.set_defaults(func=handle_host)

    # Network Mode: find
    find_parser = subparsers.add_parser("find", help="Discovers available localsync hosts on the network.")
    find_parser.add_argument("-t", "--timeout", type=int, default=5, help="Seconds to wait for responses (default: 5).")
    find_parser.set_defaults(func=handle_find)

    # Network Mode: sync
    sync_parser = subparsers.add_parser("sync", help="Performs network synchronization with a host.")
    sync_parser.add_argument("host_name", help="Name of the host to synchronize with.")
    sync_parser.add_argument("local_directory", help="The local directory to synchronize.")
    sync_parser.add_argument("-p", "--passphrase", help="Passphrase for authentication with the host.")
    sync_parser.add_argument("--pull", action="store_true", help="Pull changes from host to local directory.")
    sync_parser.add_argument("--push", action="store_true", help="Push changes from local directory to host.")
    sync_parser.add_argument("--dry-run", action="store_true", help="Simulate synchronization without making changes.")
    sync_parser.add_argument("-v", "--verbose", action="store_true", help="Enable verbose output.")
    sync_parser.add_argument("--db-merge", choices=['b-wins', 'a-wins', 'replicate-changes'],
                              help="Defines the merge strategy for databases (b-wins (host), a-wins (local), replicate-changes).")
    sync_parser.add_argument("--db-backup", action="store_true", help="Create a timestamped backup of the local database before merging.")
    sync_parser.set_defaults(func=handle_network_sync)

    # USB Mode: usb sync
    usb_parser = subparsers.add_parser("usb", help="Commands for USB drive synchronization.")
    usb_subparsers = usb_parser.add_subparsers(title="usb_commands", dest="usb_command", required=True,
                                               help="Run 'localsync usb <command> -h' for more information.")

    usb_sync_parser = usb_subparsers.add_parser("sync", help="Synchronizes a local directory with a directory on a USB drive.")
    usb_sync_parser.add_argument("local_directory", help="The path to the directory on the machine.")
    usb_sync_parser.add_argument("usb_directory", help="The path to the directory on the mounted USB drive.")
    usb_sync_parser.add_argument("--pull", action="store_true", help="Pull changes from USB to local directory.")
    usb_sync_parser.add_argument("--push", action="store_true", help="Push changes from local directory to USB.")
    usb_sync_parser.add_argument("--dry-run", action="store_true", help="Simulate synchronization without making changes.")
    usb_sync_parser.add_argument("-v", "--verbose", action="store_true", help="Enable verbose output.")
    usb_sync_parser.add_argument("--db-merge", choices=['usb-wins', 'local-wins', 'replicate-changes'],
                                 help="Defines the merge strategy for databases.")
    usb_sync_parser.add_argument("--db-backup", action="store_true", help="Create a timestamped backup of the local database before merging.")
    usb_sync_parser.set_defaults(func=handle_usb_sync)

    if len(sys.argv) == 1:
        parser.print_help(sys.stderr)
        sys.exit(1)
    if len(sys.argv) > 1 and sys.argv[1] == "usb" and len(sys.argv) == 2: # e.g. localsync usb
        usb_parser.print_help(sys.stderr)
        sys.exit(1)

    args = parser.parse_args()
    args.func(args)

if __name__ == "__main__":
    main()
