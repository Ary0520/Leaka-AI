"""Vault API (Chrome extension)."""
import json
import logging

from fastapi import (
    APIRouter,
    Depends,
)
from sqlalchemy.orm import Session

from ..database import get_db
from ..auth import (
    get_extension_user,
)
from ..access import (
    get_accessible_environment,
)
from ..schemas import (
    VaultCookiesRequest,
    VaultPromptsRequest,
    VaultContextResponse,
    VaultApplicationOut,
    VaultEnvironmentOut,
)

logger = logging.getLogger("revguard")

router = APIRouter()


# ---------------------------------------------------------------------------
# Vault API (Chrome Extension Integration)
# ---------------------------------------------------------------------------

@router.get("/api/vault/context", response_model=VaultContextResponse)
def get_vault_context(db: Session = Depends(get_db), user: dict = Depends(get_extension_user)):
    from ..models import Application, Environment, Workspace, WorkspaceMember
    owner_id = user["sub"]
    
    # Get all workspaces the user is a member of
    user_workspaces = db.query(WorkspaceMember.workspace_id).filter(WorkspaceMember.user_id == owner_id).all()
    workspace_ids = [w[0] for w in user_workspaces]
    
    # Also fetch apps that belong directly to the owner (personal workspace)
    apps = db.query(Application).filter(
        (Application.workspace_id.in_(workspace_ids)) | 
        ((Application.workspace_id == None) & (Application.owner_id == owner_id))
    ).all()
    
    # Fetch all workspaces for easy lookup
    workspaces = {w.id: w.name for w in db.query(Workspace).all()}
    
    # Deduplicate apps by (workspace_id, name)
    unique_apps = {}
    for app in apps:
        key = (app.workspace_id, app.name)
        if key not in unique_apps:
            unique_apps[key] = app
            
    result = []
    for (ws_id, _), app in unique_apps.items():
        ws_name = workspaces.get(ws_id, "Personal") if ws_id else "Personal"
        
        envs = db.query(Environment).filter(Environment.application_id == app.id).all()
        result.append(VaultApplicationOut(
            id=app.id,
            name=f"[{ws_name}] {app.name}",
            environments=[VaultEnvironmentOut(id=e.id, name=e.name) for e in envs]
        ))
        
    # Sort alphabetically for better UX
    result.sort(key=lambda x: x.name)
    
    return VaultContextResponse(applications=result)

@router.post("/api/vault/cookies")
def store_vault_cookies(body: VaultCookiesRequest, db: Session = Depends(get_db), user: dict = Depends(get_extension_user)):
    ls_count = 0
    if body.origins:
        ls_count = sum(len(o.localStorage) for o in body.origins)
        
    print(f"[VAULT] Received {len(body.cookies)} cookies and {ls_count} localStorage items for {body.domain}")
    
    from ..models import Environment, Application, WorkspaceMember
    owner_id = user["sub"]
    env = None
    if body.environment_id:
        # 404 unless the caller owns the environment's application (or shares its workspace).
        env = get_accessible_environment(db, body.environment_id, user)
        
    if not env and body.domain:
        # Auto-match environment by domain
        user_ws = [w[0] for w in db.query(WorkspaceMember.workspace_id).filter(WorkspaceMember.user_id == owner_id).all()]
        apps = db.query(Application).filter(
            (Application.workspace_id.in_(user_ws)) | (Application.owner_id == owner_id)
        ).all()
        app_ids = [a.id for a in apps]
        if app_ids:
            clean_domain = body.domain.replace("www.", "").strip()
            env = db.query(Environment).filter(
                Environment.application_id.in_(app_ids),
                Environment.base_url.ilike(f"%{clean_domain}%")
            ).first()
            if not env:
                env = db.query(Environment).filter(
                    Environment.application_id.in_(app_ids)
                ).order_by(Environment.id.desc()).first()

    if env:
        # Build Playwright storageState JSON
        state = {
            "cookies": [c.dict() for c in body.cookies],
            "origins": [o.dict() for o in body.origins] if body.origins else []
        }
        env.auth_strategy = "state_cache"
        env.auth_state_template = json.dumps(state)
        db.commit()
        print(f"[VAULT] Successfully saved Golden State to Environment {env.name} ({env.id})")
        return {"status": "ok", "environment_id": env.id, "environment_name": env.name, "message": f"Auth state successfully saved to {env.name}."}
            
    return {"status": "ok", "message": "Auth state received, but no matching environment was found to attach it to."}

@router.post("/api/vault/prompts")
def store_vault_prompts(body: VaultPromptsRequest, db: Session = Depends(get_db), user: dict = Depends(get_extension_user)):
    from ..models import Environment, TestCase, Application, WorkspaceMember
    
    if not body.prompts:
        return {"status": "ok", "message": "No prompts recorded"}

    if body.environment_id:
        get_accessible_environment(db, body.environment_id, user)  # 404 if foreign
        
    # Check if the prompts are raw JSON traces from the new extension
    from ..llm import get_llm
    
    is_raw_json = False
    try:
        json.loads(body.prompts[0])
        is_raw_json = True
    except:
        pass
        
    prompt_str = ""
    if is_raw_json:
        try:
            llm = get_llm(user["sub"])
            system_prompt = """You are an expert QA Engineer. 
I will provide a raw JSON array of DOM events recorded by a user interacting with a web app.
Your job is to translate these raw events into a clean, human-readable Natural Language test case.
Output ONLY the numbered list of steps. Do not include markdown blocks or intro text.
Example output:
1. Navigate to https://app.com
2. Click on the "Settings" button
3. Type "admin" into the "Username" field
4. Press Enter
"""
            raw_data = "[\n" + ",\n".join(body.prompts) + "\n]"
            
            import asyncio
            from browser_use.llm.openai.serializer import UserMessage, SystemMessage as BUSystemMessage
            async def run_llm():
                return await llm.ainvoke([
                    BUSystemMessage(content=system_prompt),
                    UserMessage(content=f"Raw trace:\n{raw_data}")
                ])
                
            try:
                loop = asyncio.get_event_loop()
            except RuntimeError:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                
            if loop.is_running():
                import nest_asyncio
                nest_asyncio.apply()
                response = asyncio.run(run_llm())
            else:
                response = loop.run_until_complete(run_llm())
                
            # browser_use returns ChatInvokeCompletion with .completion field (not .content)
            raw_completion = response.completion
            if hasattr(raw_completion, 'content'):
                prompt_str = raw_completion.content.strip()
            else:
                prompt_str = str(raw_completion).strip()
        except Exception as e:
            import traceback
            traceback.print_exc()
            # Fallback if LLM fails or is not configured
            prompt_str = f"LLM Translation Error: {str(e)}\n" + "\n".join([f"{i+1}. Interacted with element (raw trace fallback)" for i, p in enumerate(body.prompts)])
    else:
        prompt_str = "\n".join([f"{i+1}. {p}" for i, p in enumerate(body.prompts)])
    owner_id = user["sub"]
    workspace_id = None
    
    if not body.environment_id and body.prompts:
        user_ws = [w[0] for w in db.query(WorkspaceMember.workspace_id).filter(WorkspaceMember.user_id == owner_id).all()]
        apps = db.query(Application).filter(
            (Application.workspace_id.in_(user_ws)) | (Application.owner_id == owner_id)
        ).all()
        app_ids = [a.id for a in apps]
        if app_ids:
            # Check if any prompt contains the base_url or domain of an environment
            for p in body.prompts:
                for app in apps:
                    matched_env = db.query(Environment).filter(Environment.application_id == app.id).first()
                    if matched_env and (matched_env.base_url in p or app.name.lower() in p.lower()):
                        body.environment_id = matched_env.id
                        break
                if body.environment_id:
                    break
            if not body.environment_id:
                # Default to the most recent environment
                latest_env = db.query(Environment).filter(Environment.application_id.in_(app_ids)).order_by(Environment.id.desc()).first()
                if latest_env:
                    body.environment_id = latest_env.id

    if body.environment_id:
        # Client-supplied id: must belong to the caller (404 otherwise), else the new
        # test case would be filed into another tenant's workspace.
        env = get_accessible_environment(db, body.environment_id, user)
        app = db.query(Application).filter(Application.id == env.application_id).first()
        if app:
            workspace_id = app.workspace_id
                
    # Generate a heuristic enterprise test name
    test_name = body.name
    if not test_name:
        domain = "Application"
        action = "Navigation Flow"
        for p in body.prompts:
            if "Navigate to" in p:
                parts = p.split("://")
                if len(parts) > 1:
                    domain = parts[1].split("/")[0]
                    # Clean up common subdomains
                    domain = domain.replace("www.", "").split(".")[0].capitalize()
            elif "Click on" in p and action == "Navigation Flow":
                target = p.replace("Click on ", "").replace("the ", "").replace(" button", "").replace('"', '')
                action = f"{target} Flow"
            elif "Type " in p and action == "Navigation Flow":
                action = "Form Submission Flow"
        test_name = f"[{domain}] {action}"

    tc = TestCase(
        owner_id=owner_id,
        workspace_id=workspace_id,
        name=test_name,
        prompt=f"Execute the following recorded flow precisely:\n{prompt_str}",
        environment_id=body.environment_id,
    )
    db.add(tc)
    db.commit()
    
    return {"status": "ok", "message": f"Recorded flow with {len(body.prompts)} steps saved to Vault."}
