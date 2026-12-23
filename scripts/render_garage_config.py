import os
from pathlib import Path


rpc_secret = os.environ["GARAGE_RPC_SECRET"]
if len(rpc_secret) != 64 or any(character not in "0123456789abcdef" for character in rpc_secret):
    raise SystemExit("GARAGE_RPC_SECRET must be 64 lowercase hexadecimal characters")

config = f"""\
metadata_dir = "/var/lib/garage/meta"
data_dir = "/var/lib/garage/data"
db_engine = "sqlite"
replication_factor = 1
rpc_bind_addr = "[::]:3901"
rpc_public_addr = "127.0.0.1:3901"
rpc_secret = "{rpc_secret}"

[s3_api]
s3_region = "garage"
api_bind_addr = "[::]:3900"
root_domain = ".s3.garage.localhost"
public_endpoint = "http://localhost:3900"
"""

config_path = Path(".local/garage.toml")
config_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
config_path.write_text(config, encoding="utf-8")
config_path.chmod(0o600)
