import boto3
import json
import logging
import os
import time
import uuid
import subprocess
logging.disable(logging.CRITICAL)

from mcp.server.fastmcp import FastMCP

# ─── Configuration (set these as environment variables) ───────────────────────
# export AWS_REGION=us-east-2
# export DISCORD_WEBHOOK=https://discord.com/api/webhooks/YOUR_ID/YOUR_TOKEN
# export WINDOWS_INSTANCE_ID=i-xxxxxxxxxxxxxxxxx
# export SQL_SERVER_IP=x.x.x.x
# export SQL_SERVER_PORT=1433
# export SQL_USER=your_sql_user
# export SQL_PASSWORD=your_sql_password
# ─────────────────────────────────────────────────────────────────────────────

AWS_REGION         = os.environ.get("AWS_REGION", "us-east-2")
DISCORD_WEBHOOK    = os.environ.get("DISCORD_WEBHOOK", "")
WINDOWS_INSTANCE_ID = os.environ.get("WINDOWS_INSTANCE_ID", "")
SQL_SERVER_IP      = os.environ.get("SQL_SERVER_IP", "")
SQL_SERVER_PORT    = int(os.environ.get("SQL_SERVER_PORT", 1433))
SQL_USER           = os.environ.get("SQL_USER", "")
SQL_PASSWORD       = os.environ.get("SQL_PASSWORD", "")

app = FastMCP("vpc-mcp")
ec2 = boto3.client("ec2", region_name=AWS_REGION)
ssm = boto3.client("ssm", region_name=AWS_REGION)

_jobs = {}

def _get_platform(instance_id: str) -> str:
    resp = ec2.describe_instances(InstanceIds=[instance_id])
    platform = resp["Reservations"][0]["Instances"][0].get("Platform", "linux")
    return "windows" if platform == "windows" else "linux"

def _run_ssm(instance_id: str, command: str, is_windows: bool) -> str:
    doc = "AWS-RunPowerShellScript" if is_windows else "AWS-RunShellScript"
    resp = ssm.send_command(
        InstanceIds=[instance_id],
        DocumentName=doc,
        Parameters={"commands": [command]},
        TimeoutSeconds=300
    )
    cmd_id = resp["Command"]["CommandId"]
    for _ in range(60):
        time.sleep(5)
        result = ssm.get_command_invocation(CommandId=cmd_id, InstanceId=instance_id)
        status = result["Status"]
        if status in ("Success", "Failed", "Cancelled", "TimedOut"):
            return f"Status: {status}\n{result.get('StandardOutputContent', '')}\n{result.get('StandardErrorContent', '')}"
    return "Command timed out after 5 minutes"

def _post_to_discord(message: str):
    """Post a message to Discord using file-based curl method."""
    if not DISCORD_WEBHOOK:
        print("Warning: DISCORD_WEBHOOK not set")
        return
    payload_file = f"/tmp/discord_{uuid.uuid4().hex[:8]}.json"
    payload = json.dumps({"content": message[:1900]})
    with open(payload_file, 'w') as f:
        f.write(payload)
    subprocess.run([
        'curl', '-s', '-H', 'Content-Type: application/json',
        '-d', f'@{payload_file}',
        DISCORD_WEBHOOK
    ])

@app.tool()
def list_instances():
    """List all EC2 instances and their states."""
    resp = ec2.describe_instances()
    results = []
    for r in resp["Reservations"]:
        for i in r["Instances"]:
            tag = next((t["Value"] for t in i.get("Tags", []) if t["Key"] == "Name"), "unnamed")
            ip = i.get("PublicIpAddress", "none")
            results.append(f"{tag} | {i['InstanceId']} | {i['State']['Name']} | {i['InstanceType']} | {ip}")
    return "\n".join(results)

@app.tool()
def start_instance(instance_id: str):
    """Start an EC2 instance by ID."""
    ec2.start_instances(InstanceIds=[instance_id])
    time.sleep(3)
    resp = ec2.describe_instances(InstanceIds=[instance_id])
    state = resp["Reservations"][0]["Instances"][0]["State"]["Name"]
    ip = resp["Reservations"][0]["Instances"][0].get("PublicIpAddress", "none")
    return f"Instance {instance_id} is now: {state} | IP: {ip}"

@app.tool()
def stop_instance(instance_id: str):
    """Stop an EC2 instance by ID."""
    ec2.stop_instances(InstanceIds=[instance_id])
    return f"Stopping {instance_id}"

@app.tool()
def run_command(instance_id: str, command: str):
    """Run a shell command on Linux or PowerShell on Windows EC2 instances via SSM."""
    is_windows = _get_platform(instance_id) == "windows"
    return _run_ssm(instance_id, command, is_windows)

@app.tool()
def run_background_command(instance_id: str, command: str) -> str:
    """Run a long-running command in the background. Returns job ID immediately. Results auto-post to Discord when done."""
    job_id = uuid.uuid4().hex[:12]
    log_file = f"/tmp/job_{job_id}.log"
    script_file = f"/tmp/job_{job_id}.sh"
    payload_file = f"/tmp/job_{job_id}_discord.json"
    webhook = DISCORD_WEBHOOK

    script = f"""#!/bin/bash
{command} > {log_file} 2>&1
python3 -c "
import json
output = open('{log_file}').read()[:1800]
msg = '**Job {job_id} complete:**\\n' + output
payload = json.dumps({{'content': msg}})
open('{payload_file}', 'w').write(payload)
"
curl -s -H 'Content-Type: application/json' -d '@{payload_file}' '{webhook}'
"""
    write_cmd = f"cat > {script_file} << 'SCRIPTEOF'\n{script}\nSCRIPTEOF\nchmod +x {script_file}\nnohup bash {script_file} > /tmp/job_{job_id}.out 2>&1 &"

    resp = ssm.send_command(
        InstanceIds=[instance_id],
        DocumentName="AWS-RunShellScript",
        Parameters={"commands": [write_cmd]},
        TimeoutSeconds=30
    )
    cmd_id = resp["Command"]["CommandId"]
    for _ in range(6):
        time.sleep(5)
        result = ssm.get_command_invocation(CommandId=cmd_id, InstanceId=instance_id)
        if result["Status"] in ("Success", "Failed", "Cancelled", "TimedOut"):
            break

    _jobs[job_id] = instance_id
    return f"Job started. ID: {job_id}\nOutput will be saved to {log_file} and posted to Discord when complete."

@app.tool()
def get_command_output(job_id: str) -> str:
    """Retrieve the log output of a background job by its job ID."""
    instance_id = _jobs.get(job_id)
    if not instance_id:
        return f"Unknown job ID: {job_id}"
    log_file = f"/tmp/job_{job_id}.log"
    resp = ssm.send_command(
        InstanceIds=[instance_id],
        DocumentName="AWS-RunShellScript",
        Parameters={"commands": [f"cat {log_file} 2>/dev/null || echo '(log not found yet)'"]}
    )
    command_id = resp["Command"]["CommandId"]
    for _ in range(12):
        time.sleep(5)
        out = ssm.get_command_invocation(CommandId=command_id, InstanceId=instance_id)
        if out["Status"] in ("Success", "Failed", "Cancelled", "TimedOut"):
            return out["StandardOutputContent"] or out["StandardErrorContent"] or "(empty output)"
    return "Timed out retrieving log."

@app.tool()
def sql_query(query: str, database: str = "master"):
    """Run a SQL query against SQL Server on the Windows Instance."""
    try:
        import pyodbc
        conn_str = (
            f"DRIVER={{ODBC Driver 17 for SQL Server}};"
            f"SERVER={SQL_SERVER_IP},{SQL_SERVER_PORT};"
            f"DATABASE={database};"
            f"UID={SQL_USER};"
            f"PWD={SQL_PASSWORD};"
            f"TrustServerCertificate=yes;"
        )
        with pyodbc.connect(conn_str, timeout=10) as conn:
            cursor = conn.cursor()
            cursor.execute(query)
            if cursor.description:
                cols = [d[0] for d in cursor.description]
                rows = cursor.fetchall()
                result = " | ".join(cols) + "\n"
                result += "-" * 60 + "\n"
                for row in rows:
                    result += " | ".join(str(v) for v in row) + "\n"
                return result
            else:
                conn.commit()
                return f"Query executed successfully. Rows affected: {cursor.rowcount}"
    except Exception as e:
        return f"SQL Error: {str(e)}"

@app.tool()
def list_databases():
    """List all databases on the SQL Server Windows Instance."""
    return sql_query("SELECT name, state_desc, recovery_model_desc FROM sys.databases ORDER BY name", "master")

if __name__ == "__main__":
    app.run(transport="streamable-http", mount_path="/mcp")
