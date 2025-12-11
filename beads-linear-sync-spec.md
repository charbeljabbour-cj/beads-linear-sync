# Beads ↔ Linear Python Sync – Design Spec

## 0. Scope

This document describes how to build a **Python-based sync** between:

- **Beads** (local, repo-backed issue graph used by AI agents)
- **Linear** (team/client-facing tracker)

We focus on **two phases**:

1. **Phase 1 – One-way sync (Beads → Linear)**  
   Triggered via a **Claude “Stop” hook** that runs a shell script + Python sync after each agent session.

2. **Phase 2 – Two-way sync (Beads ↔ Linear)**  
   Add a Linear → Beads flow **without using webhooks**, via periodic / on-hook polling of Linear.

Out of scope:

- Linear webhooks
- Comment syncing
- Attachment syncing
- Multi-tenant / multi-Linear-workspace support


---

## 1. High-Level Architecture

### 1.1 Mental model

- **Beads** is the **source of truth for execution** (what the AI agent actually works on).
- **Linear** is the **source of truth for project visibility** (PMs, stakeholders, clients).

Agents **only use Beads (`bd`)**. Linear updates are handled **behind the scenes** by:

- A Claude hook (`Stop`) → runs a shell script:
  - `beads_linear_sync.sh` → calls  
  - `beads_linear_sync.py` (the Python sync engine)

### 1.2 Data flow

**Phase 1 (Beads → Linear)**

1. Agent works:
   - Creates/updates/completes Beads issues via `bd` commands.
2. Claude finishes responding → `Stop` hook fires.
3. Hook script:
   - Moves to project root (`$CLAUDE_PROJECT_DIR`).
   - Runs `bd sync` so Beads JSONL is up to date.
   - Runs `beads_linear_sync.py --mode push`.
4. Python script:
   - Reads Beads issue JSONL.
   - For each Beads issue:
     - If it has no Linear mapping → creates a new Linear issue.
     - If it has a mapping → updates that Linear issue.
   - Stores the Linear mapping back into Beads via `external_ref`.

**Phase 2 (Two-way)**

Same as above, **plus**:

- Before pushing to Linear, script **pulls** changes from Linear:
  - `beads_linear_sync.py --mode pull-push`
  - Step 1: fetch modified Linear issues since last sync.
  - Step 2: update relevant Beads issues.
  - Step 3: push Beads changes back to Linear.

No webhooks; all “Linear → Beads” is done via polling/diff whenever the script runs.


---

## 2. Data Model & Mapping

### 2.1 Beads

We assume Beads stores issues as **JSON Lines** (one JSON per line) in something like:

- `.beads/issues.jsonl` (or equivalent in your Beads version)

Minimal fields we need (per issue):

- `id` (string) – Beads internal ID.
- `title` (string).
- `status` (string), e.g.:
  - `"todo"`, `"in_progress"`, `"blocked"`, `"done"`, etc.
- `description` (string) – optional but useful.
- `external_ref` (string or null):
  - Will be used to store the Linear mapping, e.g. `"linear:<linear_issue_id>"`.
- `updated_at` (string / ISO datetime) – used to find newest changes and resolve conflicts.

> The exact schema may depend on your Beads version; the script should be written defensively and log any unexpected fields.

### 2.2 Linear

Key entities from Linear:

- **Issue**
  - `id` (UUID-like string) – stable internal ID.
  - `identifier` (e.g. `"ENG-123"`) – human-readable key.
  - `title`
  - `description`
  - `state` (status)
  - `priority`
  - `team` and optionally `project`
  - `updatedAt` (ISO datetime)

We will map to/from:

- **Linear team**: configured via env var or config (e.g. `LINEAR_TEAM_KEY` or `LINEAR_TEAM_ID`).
- Optionally **project**: `LINEAR_PROJECT_ID`.

### 2.3 Mapping `external_ref`

We use `external_ref` in Beads to map to Linear issues.

**Format:**

```text
external_ref = "linear:<LinearIssueID>"
```

Where `<LinearIssueID>` is the internal Linear `id` (not the human identifier like `ENG-123`).

Example:

```json
{
  "id": "bd-123",
  "title": "Implement checkout discount",
  "status": "in_progress",
  "external_ref": "linear:7cfcfb88-1d2b-46ee-8f31-a6666f123abc"
}
```

This gives:

- `bd-123` ↔ Linear issue with `id = 7cfc...abc`.

> A helper function in the script should parse `external_ref` and safely handle missing/invalid values.


### 2.4 Status mapping

Define a **single source of truth map** in Python, for example:

```python
BEADS_TO_LINEAR_STATE = {
    "todo": "Backlog",
    "in_progress": "In Progress",
    "blocked": "Blocked",
    "done": "Done",
}

LINEAR_TO_BEADS_STATUS = {
    "Backlog": "todo",
    "Todo": "todo",
    "In Progress": "in_progress",
    "Blocked": "blocked",
    "Done": "done",
}
```

We’ll need to:

- Fetch the list of Linear states (per team) once at startup.
- Build a mapping of `state.name` → `state.id`.
- Use these IDs when calling `issueCreate` / `issueUpdate`.

Note: Name matching should be case-insensitive and handle slight naming differences gracefully (log warnings).


---

## 3. Configuration & Secrets

### 3.1 Environment variables

Use environment variables (not committed) to configure the sync:

- `LINEAR_API_KEY` – Linear personal API key.
- `LINEAR_TEAM_ID` – internal Linear team ID (preferred)  
  or
- `LINEAR_TEAM_KEY` – team key (e.g. `"ENG"`) that the script can resolve to an ID via API.
- Optional:
  - `LINEAR_PROJECT_ID` – if all issues should attach to the same project.
  - `BEADS_JSONL_PATH` – if the Beads JSONL file path differs from default.
  - `BEADS_SYNC_STATE_FILE` – path to a small JSON state file (see 5.3).

These can be set in your shell, dev container, or CI environment. For local development, use `.env` or similar, but **do not commit API keys.**


### 3.2 Repository layout

Proposed structure:

```text
.
├── .claude/
│   ├── hooks/
│   │   ├── beads_linear_sync.sh
│   │   └── beads_linear_sync.py
│   └── settings.local.json
└── .beads/
    └── issues.jsonl (example; actual filename depends on Beads)
```

The `.claude` directory contains:

- Hook configuration (`settings.local.json`).
- Hook scripts (`beads_linear_sync.sh`, `beads_linear_sync.py`).


---

## 4. Claude Hook Setup (Command Finish → Sync)

### 4.1 Hook configuration

Create (or edit) `.claude/settings.local.json` in the repo:

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": ""$CLAUDE_PROJECT_DIR"/.claude/hooks/beads_linear_sync.sh"
          }
        ]
      }
    ]
  }
}
```

Notes:

- `Stop` hook runs when Claude finishes responding in this project.
- `$CLAUDE_PROJECT_DIR` ensures the path is correct regardless of the current working directory.

### 4.2 Shell hook script

File: `.claude/hooks/beads_linear_sync.sh`

```bash
#!/usr/bin/env bash
set -euo pipefail

cd "$CLAUDE_PROJECT_DIR"

LOCK=".beads/.linear-sync.lock"

# Prevent parallel runs: if lock dir exists, exit silently
if ! mkdir -p "$(dirname "$LOCK")" 2>/dev/null; then
  # best-effort; directory might already exist
  :
fi

if ! mkdir "$LOCK" 2>/dev/null; then
  exit 0
fi
trap 'rmdir "$LOCK"' EXIT

# Ensure Beads local state is synced (implementation depends on Beads version)
if command -v bd >/dev/null 2>&1; then
  bd sync || true
fi

# Require Linear API key; if missing, skip to avoid noisy failures
if [ "${LINEAR_API_KEY:-}" = "" ]; then
  echo "LINEAR_API_KEY not set; skipping Beads→Linear sync" >&2
  exit 0
fi

# Phase 1: one-way push
python3 ".claude/hooks/beads_linear_sync.py" --mode push || true
```

Make it executable:

```bash
chmod +x .claude/hooks/beads_linear_sync.sh
```


---

## 5. Python Sync Script Design

File: `.claude/hooks/beads_linear_sync.py`

### 5.1 Responsibilities

The script must:

1. Parse CLI arguments:
   - `--mode push` (Phase 1)
   - `--mode pull-push` (Phase 2)
2. Load configuration from env vars.
3. Load Beads issues from JSONL.
4. For each mode:
   - **Push**:
     - Map Beads → Linear (create/update).
   - **Pull-Push**:
     - Pull changed Linear issues since last sync.
     - Update corresponding Beads issues.
     - Then push Beads → Linear again.
5. Track **sync state** (e.g. last sync timestamps / hashes) to minimize API calls.
6. Handle errors gracefully; log warnings, not crash the agent.


### 5.2 CLI interface

Example:

```bash
python3 .claude/hooks/beads_linear_sync.py   --mode push   --beads-jsonl .beads/issues.jsonl   --state-file .beads/linear_sync_state.json
```

Arguments:

- `--mode` (required): `"push"` or `"pull-push"`.
- `--beads-jsonl` (optional): path to Beads JSONL file. Default: `.beads/issues.jsonl`.
- `--state-file` (optional): path to state file. Default: `.beads/linear_sync_state.json`.


### 5.3 Sync state file

`linear_sync_state.json` (example):

```json
{
  "last_linear_pull_at": "2025-01-01T12:00:00Z",
  "last_beads_push_hash": "abc123def456"
}
```

- `last_linear_pull_at`: ISO timestamp of last Linear pull.
- `last_beads_push_hash`: a hash (e.g. SHA256) of Beads issues content used to detect if Beads changed since last push.

This is used for:

- **Phase 1**:
  - If the Beads hash is unchanged, we can skip the Linear push.
- **Phase 2**:
  - Use `last_linear_pull_at` as a `updatedAt >=` filter when fetching Linear issues.


### 5.4 Reading Beads JSONL

Pseudo-code:

```python
import json

def load_beads_issues(path):
    issues = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                issues.append(json.loads(line))
            except json.JSONDecodeError:
                # log and skip malformed line
                continue
    return issues
```

The script should be robust against:

- Empty lines
- Malformed JSON (skip + log)


### 5.5 Talking to Linear (GraphQL)

- Endpoint: `https://api.linear.app/graphql`
- Auth header: `Authorization: <LINEAR_API_KEY>`

Recommended: use `requests` library.

Example helper:

```python
import os
import requests

LINEAR_API_URL = "https://api.linear.app/graphql"

def linear_graphql(query, variables=None):
    headers = {
        "Authorization": os.environ["LINEAR_API_KEY"],
        "Content-Type": "application/json",
    }
    payload = {"query": query, "variables": variables or {}}
    resp = requests.post(LINEAR_API_URL, json=payload, headers=headers, timeout=10)
    resp.raise_for_status()
    data = resp.json()
    if "errors" in data:
        raise RuntimeError(f"Linear GraphQL errors: {data['errors']}")
    return data["data"]
```

The script should centralize all Linear calls through this helper to:

- Handle errors consistently.
- Possibly detect rate limits and back off (retry later).


### 5.6 Phase 1: Beads → Linear (Push Mode)

#### 5.6.1 Process overview

1. Load state file and compute current Beads hash.
2. If hash == `last_beads_push_hash`: exit early (no changes).
3. Load Beads issues.
4. Build mapping `beads_id → issue`.
5. For each Beads issue:
   - Parse `external_ref` to get `linear_issue_id` (if any).
   - If missing:
     - Create Linear issue.
     - Write mapping back to Beads (see 5.6.3).
   - If present:
     - Check if Beads updated after last push; if yes, update Linear issue.
6. Update `last_beads_push_hash` in state file and save.


#### 5.6.2 Creating a Linear issue

GraphQL mutation (simplified):

```graphql
mutation IssueCreate($input: IssueCreateInput!) {
  issueCreate(input: $input) {
    issue {
      id
      identifier
      url
      updatedAt
    }
  }
}
```

`IssueCreateInput` fields you’ll use:

- `title`
- `description`
- `teamId`
- `projectId` (optional)
- `stateId` (from mapping)
- `priority` (optional, can derive from Beads metadata if available)

The Python call:

```python
def create_linear_issue(beads_issue, team_id, state_id, project_id=None):
    input_data = {
        "title": beads_issue["title"],
        "description": beads_issue.get("description") or "",
        "teamId": team_id,
        "stateId": state_id,
    }
    if project_id:
        input_data["projectId"] = project_id

    data = linear_graphql(
        '''
        mutation IssueCreate($input: IssueCreateInput!) {
          issueCreate(input: $input) {
            issue {
              id
              identifier
              url
              updatedAt
            }
          }
        }
        ''',
        {"input": input_data},
    )
    return data["issueCreate"]["issue"]
```


#### 5.6.3 Writing `external_ref` back to Beads

You have two options:

1. **Preferred** – Use `bd` CLI to update external_ref:
   - Example: `bd update <id> --external-ref linear:<linear_id>`
   - Called from the Python script via `subprocess.run()`.

2. **Alternative** – Directly rewrite JSONL:
   - Read all issues into memory, modify the target issue, rewrite entire file.
   - Less “official”, but simple.

Option 1 keeps Beads state consistent with its own tooling.

Example (Option 1):

```python
import subprocess

def set_beads_external_ref(beads_id, linear_issue_id):
    ref = f"linear:{linear_issue_id}"
    subprocess.run(
        ["bd", "update", beads_id, "--external-ref", ref],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
```


#### 5.6.4 Updating an existing Linear issue

GraphQL mutation:

```graphql
mutation IssueUpdate($id: String!, $input: IssueUpdateInput!) {
  issueUpdate(id: $id, input: $input) {
    issue {
      id
      identifier
      url
      updatedAt
    }
  }
}
```

Use `IssueUpdateInput` for:

- `title`
- `description`
- `stateId`
- `priority`

The script should only update fields that are meaningful to change from the Beads side.


---

## 6. Phase 2: Two-Way Sync (Without Webhooks)

In this phase, `--mode pull-push` will:

1. **Pull from Linear** (Linear → Beads).
2. **Push from Beads** (Beads → Linear) using the Phase 1 logic.

### 6.1 Pull Strategy

Using the state file:

- Use `last_linear_pull_at` for a `updatedAt >=` filter in Linear queries.
- For each returned Linear issue:
  - Find the corresponding Beads issue (by `external_ref`).
  - Compare timestamps:
    - If Linear is newer → apply changes to Beads (status, title, description).
    - If Beads is newer → leave it; Phase 1’s “push” will propagate.

This gives a **“last writer wins”** model with timestamps.


### 6.2 Fetch updated Linear issues

GraphQL query example:

```graphql
query IssuesUpdatedSince($teamId: String!, $updatedAfter: DateTime!) {
  issues(
    filter: {
      team: { id: { eq: $teamId } }
      updatedAt: { gte: $updatedAfter }
    }
    first: 100
  ) {
    nodes {
      id
      identifier
      title
      description
      updatedAt
      state {
        id
        name
      }
    }
    pageInfo {
      hasNextPage
      endCursor
    }
  }
}
```

The script should:

- Handle pagination (loop until `hasNextPage` is false).
- Accumulate all relevant issues.

### 6.3 Updating Beads from Linear

For each Linear issue:

1. Derive `external_ref = "linear:<id>"`.
2. Find Beads issue where `external_ref` matches.
3. If none found:
   - Option A: ignore (only sync issues already linked by Phase 1).
   - Option B: create a new Beads issue (optional; more complex).
4. If found:
   - Compare timestamps:
     - Parse Beads `updated_at` and Linear `updatedAt`.
   - If Linear is newer:
     - Determine new Beads `status` from Linear state name (using `LINEAR_TO_BEADS_STATUS`).
     - Optionally update title/description.
     - Apply changes via `bd update` CLI.

Example:

```python
def update_beads_from_linear(beads_issue, linear_issue):
    # Decide fields to override from Linear
    beads_issue["title"] = linear_issue["title"]
    beads_issue["description"] = linear_issue.get("description") or beads_issue.get("description", "")
    beads_issue["status"] = map_linear_state_to_beads(linear_issue["state"]["name"])
    # Call bd update
    args = [
        "bd", "update", beads_issue["id"],
        "--title", beads_issue["title"],
        "--status", beads_issue["status"],
    ]
    # description may be long; consider passing via stdin or a file
    subprocess.run(args, check=True)
```


### 6.4 Conflict & loop prevention

We want to avoid:

- Infinite loops: Linear update → Beads update → Linear update → …

Approach:

1. **Use timestamps**:
   - Only propagate updates from the side that has the newer `updated_at`.
2. **State file**:
   - `last_linear_pull_at` updated after a successful pull.
   - If a Linear issue is updated as part of push, `updatedAt` will change, but the next pull will see it and compare timestamps vs Beads `updated_at`. If Beads has the same or newer timestamp, no further Beads changes, so no loop.
3. **Do not immediately re-run sync**:
   - Hooks already run often enough; no need to trigger additional syncs after each API call.


---

## 7. Testing Plan

### 7.1 Local, Phase 1 (Beads → Linear only)

1. **Setup**:
   - Create a test Linear team/project (or a dedicated project).
   - Set `LINEAR_API_KEY`, `LINEAR_TEAM_ID`/`LINEAR_TEAM_KEY`, `LINEAR_PROJECT_ID` in your environment.

2. **Beads test issues**:
   - Create a few Beads issues (simple titles + statuses).
   - Ensure `.beads/issues.jsonl` is populated.

3. **Manual run**:
   - Disable Claude hooks for now.
   - Run:
     ```bash
     python3 .claude/hooks/beads_linear_sync.py --mode push
     ```
   - Confirm:
     - Linear issues are created.
     - Beads issues now have `external_ref` set.

4. **Update cycle**:
   - Change a Beads issue’s status and title.
   - Re-run `--mode push`.
   - Confirm Linear issue is updated accordingly.

5. **No-change optimization**:
   - Run `--mode push` again without any changes.
   - Confirm script exits quickly (no unnecessary API calls).


### 7.2 Local, Phase 2 (Pull-Push)

1. Enable `--mode pull-push` in the hook script temporarily or run manually:
   ```bash
   python3 .claude/hooks/beads_linear_sync.py --mode pull-push
   ```
2. Manually change a Linear issue’s state/title.
3. Run `--mode pull-push`.
4. Confirm:
   - The corresponding Beads issue has been updated (status, title).
   - A subsequent `--mode pull-push` does not reapply changes redundantly.

5. Test conflict scenario:
   - Change the same issue in both Beads and Linear.
   - Decide which side “wins” based on timestamps, verify the behavior is as designed.


### 7.3 Hook integration test

1. Re-enable the `Stop` hook in `.claude/settings.local.json`.
2. Start a Claude Code session in the project.
3. Have the agent create/update Beads issues.
4. Wait for `Stop` hook to trigger automatically.
5. Confirm:
   - No blocking or visible errors for the user.
   - Linear reflects updated status after a short delay.


---

## 8. Future Extensions (Non-Goals for Now)

These are explicitly **out of scope** for this implementation, but the design should not prevent them later:

- Linear webhooks for push-based updates.
- Mapping subtasks/epics if you use complex hierarchy.
- Custom fields support.
- Per-client configuration (multiple Linear projects/workspaces).
- Rich comment/thread synchronization.

For now, we focus on:

- **Phase 1**: robust, one-way Beads → Linear sync via Claude hook.
- **Phase 2**: safe, timestamp-based two-way sync without webhooks.
