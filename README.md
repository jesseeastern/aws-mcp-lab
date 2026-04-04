# AWS MCP Lab - KaliOne MCP Server

A FastMCP server running on an AWS EC2 Kali Linux instance, enabling natural language control of your AWS pentest lab through Claude.

## Features

- **list_instances** — List all EC2 instances and their states
- **start_instance / stop_instance** — Control EC2 instances by ID
- **run_command** — Run shell commands on any instance via SSM (up to 5 min)
- **run_background_command** — Run long commands in background (nmap, Hydra etc), auto-posts results to Discord when done
- **get_command_output** — Retrieve background job output in Claude chat
- **sql_query / list_databases** — Query SQL Server on Windows EC2 instance

## Architecture

Claude (claude.ai) → MCP Server (KaliOne EC2) → AWS SSM → Target EC2 Instances → Discord Webhook

## Setup

### 1. Clone the repo
git clone https://github.com/jesseeastern/aws-mcp-lab
cd aws-mcp-lab

### 2. Install dependencies
pip install fastmcp boto3

### 3. Configure environment variables
cp .env.example .env
# Edit .env with your actual values

### 4. Run the server
python server_public.py

## Requirements

- AWS EC2 instance with IAM role attached (EC2FullAccess, SSMFullAccess)
- SSM Agent installed on all target instances
- Discord webhook URL for result notifications
- Claude Pro/Max account with MCP server configured

## IAM Policies Required

- AmazonEC2FullAccess
- AmazonSSMFullAccess
- AmazonSSMManagedInstanceCore
- AmazonVPCFullAccess

## Tools Used

- [FastMCP](https://github.com/jlowin/fastmcp)
- [boto3](https://boto3.amazonaws.com/v1/documentation/api/latest/index.html)
- AWS SSM (Systems Manager)
- Discord Webhooks
